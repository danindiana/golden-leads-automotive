#!/usr/bin/env bash
# enrich_ai.sh — Pipe the top GOLD leads through Ollama and print outreach notes.
# Usage: ./enrich_ai.sh [CSV_FILE] [TOP_N]
#
# Reads CSV, finds GOLD tier rows, sends batches of 8 to ministral-3:8b,
# prints numbered notes to stdout.  Does NOT modify the CSV.

set -euo pipefail

CSV="${1:-$(ls -t golden_leads_automotive_*.csv 2>/dev/null | head -1)}"
TOP_N="${2:-100}"
DELEGATE="/home/jeb/Documents/claude_creations/2026-03-27_181510_1774653310_ollama-delegate/delegate.sh"
MODEL="ministral-3:8b"
BATCH=8

[[ -f "$CSV" ]]      || { echo "No CSV found"; exit 1; }
[[ -f "$DELEGATE" ]] || { echo "delegate.sh not found"; exit 1; }

echo "=== AI Outreach Notes for Top $TOP_N GOLD leads ==="
echo "CSV: $CSV"
echo ""

# Extract GOLD rows: tier=GOLD, columns: tier,det_score,name,category,city,state,phone,website
# CSV header: tier,det_score,name,category,city,state,postcode,phone,website,email,...
mapfile -t GOLD_LINES < <(awk -F',' 'NR>1 && $1=="GOLD"{print}' "$CSV" | head -"$TOP_N")

TOTAL=${#GOLD_LINES[@]}
echo "Found $TOTAL GOLD leads to score"
echo ""

BATCH_NUM=0
for (( i=0; i<TOTAL; i+=BATCH )); do
    BATCH_NUM=$(( BATCH_NUM + 1 ))
    CHUNK=("${GOLD_LINES[@]:$i:$BATCH}")

    BLOCK=""
    for j in "${!CHUNK[@]}"; do
        IFS=',' read -r tier score name cat city state postcode phone website email _ <<< "${CHUNK[$j]}"
        NUM=$(( i + j + 1 ))
        BLOCK="${BLOCK}${NUM}. ${name} | ${cat} | ${city}, ${state} | web:${website:+yes}${website:-no} phone:${phone:+yes}${phone:-no}\n"
    done

    PROMPT="You are a B2B sales analyst. For each auto-service business below, write ONE sentence: the best outreach angle or most important red flag for a software/parts/fleet-services vendor. Be specific and direct. Number your responses.

$(printf '%b' "$BLOCK")"

    echo "--- Batch $BATCH_NUM (leads $((i+1))–$((i + ${#CHUNK[@]}))) ---"
    printf '%s' "$PROMPT" | "$DELEGATE" --quiet "$MODEL" - 2>/dev/null || echo "[batch failed]"
    echo ""
done
