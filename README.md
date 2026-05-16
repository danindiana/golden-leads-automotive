# golden-leads-automotive

5,000 golden B2B leads — automotive services across South-Central US.  
Generated from OpenStreetMap/Overpass. No API keys. No paid data sources.  
AI-enriched outreach notes via local Ollama (ministral-3:8b, on-device).

---

## Results

| Metric | Value |
|--------|-------|
| Total leads | **5,000** |
| GOLD tier (score ≥ 8) | **2,936 (58%)** |
| SILVER tier (score 5–7) | **2,064 (41%)** |
| Has phone | 2,657 (53%) |
| Has website | 2,150 (43%) |
| Has phone + website | 1,625 (32%) |
| Has email | 223 |

### By state

| State | Leads |
|-------|-------|
| TX | 3,121 |
| OK | 425 |
| LA | 315 |
| AR | 264 |
| NM | 167 |
| MS | 120 |
| TN | 58 |
| Other | 530 |

### By category

| Category | Leads |
|----------|-------|
| Auto Repair | 2,518 |
| Car Dealer | 1,174 |
| Auto Parts | 677 |
| Tire Shop | 631 |

### Score distribution (deterministic)
Scored on: website (+3), phone (+3), full address (+4), email (+2), hours (+1),
minus chain-shop penalty (−3 for Jiffy Lube, Midas, etc.)

| Score | Leads |
|-------|-------|
| 14 (max) | 107 |
| 12–13 | 845 |
| 10–11 | 553 |
| 8–9 | 1,431 |
| 5–7 | 2,064 |

---

## Files

| File | Description |
|------|-------------|
| `golden_leads_automotive.py` | Main generator — Overpass fetch + scoring + optional AI enrichment |
| `enrich_ai.sh` | Standalone AI enrichment script — pipe top GOLD leads through Ollama |
| `golden_leads_automotive_*.csv` | Generated lead CSV(s) |

---

## Quick Start

```bash
# Generate 5000 leads (Overpass fetch + deterministic scoring, ~3 min)
python3 golden_leads_automotive.py --top 5000 --no-ai

# Then run AI enrichment on top 100 GOLD leads separately
./enrich_ai.sh golden_leads_automotive_*.csv 100

# Or do it all in one pass (AI enrichment on top 200 GOLD, ~8 min extra)
python3 golden_leads_automotive.py --top 5000
```

### Flags

```
--top N        Leads in output (default: 5000)
--no-ai        Skip Ollama enrichment (fast — just fetch + score)
--out FILE     Output CSV filename
```

---

## Coverage

**Bounding box:** 25.5°N–37°N, 107°W–88°W  
**States:** TX, OK, LA, AR, NM, and partial KS/MS/TN/MO

**OSM tags queried:**
- `shop=car_repair` — independent auto repair shops
- `shop=tyres` — tire shops
- `shop=car` — car dealers / used-car lots
- `shop=car_parts` — auto parts stores
- `craft=car_repair` — smaller craft-tagged repair shops

**Raw pool:** 11,425 named businesses  
**After name+city dedup:** 8,843  
**Top 5,000 by deterministic score**

---

## Scoring Logic

```
+3  has website
+3  has phone
+2  has street address
+2  has city
+1  has postcode
+2  has email
+1  has opening_hours
−3  known chain (Jiffy Lube, Midas, Pep Boys, etc.)
```

Tiers: **GOLD** ≥ 8 · **SILVER** 5–7 · **BRONZE** < 5

---

## AI Enrichment (Ollama)

`enrich_ai.sh` sends batches of 8 GOLD leads to `ministral-3:8b` running locally.
For each lead the model writes one sentence: the best outreach angle or most
important red flag for a software / parts / fleet-services vendor.

Example output:
> **Swedish Auto Repair (Austin, TX)** — *"Appeal to their Austin-based luxury vehicle
> focus with premium parts sourcing — offer a 10% discount on high-end OEM parts for
> their client base."*
>
> **Fox Towing and Recovery (Houston, TX)** — *"Flag their limited digital dispatch tools
> as a red flag — propose a mobile-friendly fleet management app to cut response times
> and improve recovery efficiency."*

---

## Dependencies

- Python 3.10+ (stdlib only — no pip installs)
- Overpass API (free, no key)
- Ollama at `localhost:11434` with `ministral-3:8b` (for enrichment only)
- `delegate.sh` from [ollama-delegate](https://github.com/danindiana/ollama-delegate)
