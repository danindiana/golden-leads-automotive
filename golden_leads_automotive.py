#!/usr/bin/env python3
"""
golden_leads_automotive.py
──────────────────────────
Pull automotive-service businesses from OpenStreetMap/Overpass across the
South-Central US, score for data completeness + signal quality, batch-analyse
the top tier with local Ollama, and output a ranked 5 000-lead CSV.

Coverage bbox: TX, OK, LA, AR, NM, KS (partial)  ~25.5°N–37°N, 107°W–88°W

Categories pulled:
  shop=car_repair   independent auto repair
  shop=tyres        tire shops
  shop=car          car dealers / used lots
  shop=car_parts    auto parts stores
  craft=car_repair  smaller craft-tagged repair shops

Usage:
  python3 golden_leads_automotive.py                  # full run, top 5000
  python3 golden_leads_automotive.py --top 500        # faster dev run
  python3 golden_leads_automotive.py --no-ai          # skip Ollama scoring
  python3 golden_leads_automotive.py --out my.csv     # custom output path
"""

import argparse
import csv
import json
import math
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

# ── config ────────────────────────────────────────────────────────────────────
OVERPASS_URL   = "https://overpass-api.de/api/interpreter"
USER_AGENT     = "geoping-local-businesses/0.1 (+research)"
DELEGATE       = os.path.expanduser(
    "~/Documents/claude_creations/"
    "2026-03-27_181510_1774653310_ollama-delegate/delegate.sh"
)
AI_MODEL       = "ministral-3:8b"
AI_BATCH_SIZE  = 8        # leads per Ollama call (smaller = faster per call)
AI_TOP_N       = 200      # only AI-score the top N by deterministic score

# South-Central US: TX, OK, LA, AR, NM, KS partial
BBOX = (25.5, -106.7, 37.0, -88.0)

CATEGORIES = [
    ('shop',  'car_repair',  'Auto Repair'),
    ('shop',  'tyres',       'Tire Shop'),
    ('shop',  'car',         'Car Dealer'),
    ('shop',  'car_parts',   'Auto Parts'),
    ('craft', 'car_repair',  'Auto Craft'),
]

# ── data model ────────────────────────────────────────────────────────────────
@dataclass
class Lead:
    osm_id:         str   = ""
    osm_type:       str   = ""
    category:       str   = ""
    name:           str   = ""
    lat:            float = 0.0
    lon:            float = 0.0
    phone:          str   = ""
    website:        str   = ""
    email:          str   = ""
    street:         str   = ""
    city:           str   = ""
    state:          str   = ""
    postcode:       str   = ""
    opening_hours:  str   = ""
    brand:          str   = ""
    operator:       str   = ""
    det_score:      int   = 0    # deterministic completeness score
    ai_note:        str   = ""   # Ollama qualitative note
    tier:           str   = ""   # GOLD / SILVER / BRONZE

# ── overpass ──────────────────────────────────────────────────────────────────
def overpass_post(query: str, timeout: int = 120) -> dict:
    data = urllib.parse.urlencode({"data": query}).encode()
    req  = urllib.request.Request(
        OVERPASS_URL, data=data,
        headers={"User-Agent": USER_AGENT,
                 "Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout + 10) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


def build_query(key: str, value: str, bbox: tuple, timeout: int = 120) -> str:
    b = f"{bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}"
    return (
        f'[out:json][timeout:{timeout}];'
        f'(node["{key}"="{value}"]({b});'
        f'way["{key}"="{value}"]({b}););'
        f'out center tags;'
    )


# ── tag extraction ────────────────────────────────────────────────────────────
def clean(s: Optional[str]) -> str:
    return (s or "").strip()

def extract_lat_lon(el: dict) -> tuple[float, float]:
    if "lat" in el:
        return float(el["lat"]), float(el["lon"])
    c = el.get("center", {})
    return float(c.get("lat", 0)), float(c.get("lon", 0))

def parse_element(el: dict, category: str) -> Optional[Lead]:
    tags = el.get("tags", {})
    name = clean(tags.get("name"))
    if not name:
        return None                          # unnamed — skip
    lat, lon = extract_lat_lon(el)
    if lat == 0 and lon == 0:
        return None

    lead = Lead(
        osm_id   = str(el.get("id", "")),
        osm_type = el.get("type", "node"),
        category = category,
        name     = name,
        lat      = round(lat, 6),
        lon      = round(lon, 6),
        phone    = clean(tags.get("phone") or tags.get("contact:phone")),
        website  = clean(tags.get("website") or tags.get("contact:website") or tags.get("url")),
        email    = clean(tags.get("email") or tags.get("contact:email")),
        street   = clean(
            (tags.get("addr:housenumber", "") + " " + tags.get("addr:street", "")).strip()
        ),
        city         = clean(tags.get("addr:city")),
        state        = clean(tags.get("addr:state")),
        postcode     = clean(tags.get("addr:postcode")),
        opening_hours= clean(tags.get("opening_hours")),
        brand        = clean(tags.get("brand")),
        operator     = clean(tags.get("operator")),
    )
    lead.det_score = deterministic_score(lead)
    return lead


# ── scoring ───────────────────────────────────────────────────────────────────
def deterministic_score(l: Lead) -> int:
    s = 0
    if l.website:        s += 3
    if l.phone:          s += 3
    if l.street:         s += 2
    if l.city:           s += 2
    if l.postcode:       s += 1
    if l.email:          s += 2
    if l.opening_hours:  s += 1
    # penalise known chains / franchises (lower priority for outreach)
    chain_words = {"jiffy lube", "firestone", "pep boys", "midas", "maaco",
                   "take 5", "meineke", "monro", "sears", "walmart", "costco"}
    if any(c in l.name.lower() for c in chain_words):
        s -= 3
    return max(0, s)

def assign_tier(score: int) -> str:
    if score >= 8:  return "GOLD"
    if score >= 5:  return "SILVER"
    return "BRONZE"


# ── ollama ai scoring ─────────────────────────────────────────────────────────
def ai_score_batch(leads: list[Lead]) -> None:
    """Send a batch of leads to Ollama; write 1-line notes back in-place."""
    if not os.path.exists(DELEGATE):
        print(f"  [ai] delegate.sh not found at {DELEGATE} — skipping AI scoring", file=sys.stderr)
        return

    lines = []
    for i, l in enumerate(leads, 1):
        lines.append(
            f"{i}. {l.name} | {l.category} | {l.city}, {l.state} | "
            f"web:{'yes' if l.website else 'no'} phone:{'yes' if l.phone else 'no'} "
            f"score:{l.det_score}"
        )
    block = "\n".join(lines)

    prompt = (
        "You are a B2B sales analyst evaluating auto-service businesses as leads "
        "for automotive software, parts suppliers, or fleet service providers.\n"
        "For each numbered lead below, write ONE short sentence: the most important "
        "outreach angle or red flag. Be direct and specific. "
        "Number your responses to match.\n\n"
        f"{block}"
    )

    try:
        result = subprocess.run(
            [DELEGATE, "--quiet", AI_MODEL, "-"],
            input=prompt, capture_output=True, text=True, timeout=90
        )
        output = result.stdout.strip()
    except subprocess.TimeoutExpired:
        print("  [ai] batch timed out", file=sys.stderr)
        return
    except Exception as e:
        print(f"  [ai] error: {e}", file=sys.stderr)
        return

    # Parse numbered responses back to leads
    for line in output.splitlines():
        line = line.strip()
        if not line:
            continue
        for sep in [". ", ") ", ": "]:
            if line[0].isdigit() and sep in line:
                try:
                    idx = int(line.split(sep)[0]) - 1
                    note = line.split(sep, 1)[1].strip()
                    if 0 <= idx < len(leads):
                        leads[idx].ai_note = note
                except (ValueError, IndexError):
                    pass
                break


# ── main ──────────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top",   type=int, default=5000, help="Number of leads in output (default: 5000)")
    ap.add_argument("--no-ai", action="store_true",    help="Skip Ollama AI scoring")
    ap.add_argument("--out",   default="",             help="Output CSV path")
    args = ap.parse_args()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_csv = args.out or f"golden_leads_automotive_{stamp}.csv"
    print(f"\n{'='*62}")
    print(f"  Golden Leads — Automotive Services / South-Central US")
    print(f"  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  Target: {args.top} leads  |  Output: {out_csv}")
    print(f"{'='*62}\n")

    # ── 1. Fetch from Overpass ────────────────────────────────────────────────
    all_leads: list[Lead] = []
    seen_ids: set[str] = set()

    for key, value, label in CATEGORIES:
        print(f"  Querying Overpass: {label} ({key}={value}) ...", flush=True)
        try:
            query = build_query(key, value, BBOX, timeout=120)
            payload = overpass_post(query, timeout=130)
            count_before = len(all_leads)
            for el in payload.get("elements", []):
                uid = f"{el.get('type','')}/{el.get('id','')}"
                if uid in seen_ids:
                    continue
                seen_ids.add(uid)
                lead = parse_element(el, label)
                if lead:
                    all_leads.append(lead)
            added = len(all_leads) - count_before
            print(f"    → {added} named businesses added  (total so far: {len(all_leads)})")
            time.sleep(3)   # polite delay between Overpass queries
        except Exception as e:
            print(f"    ! Error fetching {label}: {e}", file=sys.stderr)
            time.sleep(5)

    print(f"\n  Raw pool: {len(all_leads)} named businesses")

    # ── 2. Deduplicate by (name.lower, city.lower) ────────────────────────────
    seen_nc: set[tuple] = set()
    deduped: list[Lead] = []
    for l in all_leads:
        key_nc = (l.name.lower().strip(), l.city.lower().strip())
        if key_nc not in seen_nc:
            seen_nc.add(key_nc)
            deduped.append(l)
    print(f"  After name+city dedup: {len(deduped)}")

    # ── 3. Sort by deterministic score, take top ──────────────────────────────
    deduped.sort(key=lambda l: l.det_score, reverse=True)
    top_leads = deduped[:args.top]
    for l in top_leads:
        l.tier = assign_tier(l.det_score)

    gold   = sum(1 for l in top_leads if l.tier == "GOLD")
    silver = sum(1 for l in top_leads if l.tier == "SILVER")
    bronze = sum(1 for l in top_leads if l.tier == "BRONZE")
    print(f"  Score distribution — GOLD:{gold}  SILVER:{silver}  BRONZE:{bronze}")

    # ── 4. Write CSV immediately (before optional AI enrichment) ─────────────
    # CSV is written here so it exists even if AI scoring is slow / skipped.
    fields = [
        "tier", "det_score", "name", "category", "city", "state", "postcode",
        "phone", "website", "email", "street", "opening_hours",
        "brand", "operator", "lat", "lon", "osm_type", "osm_id", "ai_note",
    ]
    def write_csv():
        with open(out_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for l in top_leads:
                w.writerow({k: getattr(l, k, "") for k in fields})

    write_csv()
    print(f"  [CSV saved — {len(top_leads)} rows → {out_csv}]")

    # ── 5. AI enrichment (GOLD/SILVER only, small batches, short timeout) ─────
    if not args.no_ai:
        ai_pool = [l for l in top_leads if l.tier in ("GOLD", "SILVER")][:AI_TOP_N]
        if ai_pool:
            print(f"\n  AI scoring top {len(ai_pool)} GOLD/SILVER leads with {AI_MODEL}...")
            batches = [ai_pool[i:i+AI_BATCH_SIZE] for i in range(0, len(ai_pool), AI_BATCH_SIZE)]
            success = 0
            for idx, batch in enumerate(batches, 1):
                print(f"    Batch {idx}/{len(batches)} ...", end=" ", flush=True)
                ai_score_batch(batch)
                got = sum(1 for l in batch if l.ai_note)
                success += got
                print(f"  {got}/{len(batch)}")
            print(f"    AI notes added: {success}/{len(ai_pool)}")
            write_csv()
            print(f"  [CSV re-written with AI notes]")
        else:
            print("  No GOLD/SILVER leads for AI scoring")
    else:
        print("  [AI scoring skipped]")

    # ── 6. Summary ────────────────────────────────────────────────────────────
    has_phone   = sum(1 for l in top_leads if l.phone)
    has_website = sum(1 for l in top_leads if l.website)
    has_both    = sum(1 for l in top_leads if l.phone and l.website)
    has_email   = sum(1 for l in top_leads if l.email)
    ai_noted    = sum(1 for l in top_leads if l.ai_note)

    print(f"\n{'='*62}")
    print(f"  Output: {out_csv}")
    print(f"  Total leads:  {len(top_leads)}")
    print(f"  GOLD:         {gold}")
    print(f"  SILVER:       {silver}")
    print(f"  BRONZE:       {bronze}")
    print(f"  Has phone:    {has_phone} ({has_phone*100//max(len(top_leads),1)}%)")
    print(f"  Has website:  {has_website} ({has_website*100//max(len(top_leads),1)}%)")
    print(f"  Has both:     {has_both} ({has_both*100//max(len(top_leads),1)}%)")
    print(f"  Has email:    {has_email}")
    print(f"  AI notes:     {ai_noted}")
    print(f"{'='*62}\n")

    # Sample gold leads
    golds = [l for l in top_leads if l.tier == "GOLD"][:5]
    if golds:
        print("  Sample GOLD leads:")
        for l in golds:
            note = f" → {l.ai_note}" if l.ai_note else ""
            print(f"    [{l.det_score}] {l.name} | {l.city}, {l.state} | {l.website or l.phone}{note}")
    print()


if __name__ == "__main__":
    main()
