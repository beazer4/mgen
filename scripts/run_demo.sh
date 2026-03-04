#!/bin/bash
# Demo script for IIMGen

set -e

echo "=== IIMGen Demo ==="
echo ""

# Create output directory
mkdir -p out

# Generate minimal example
echo "1. Generating minimal example..."
python -m iimgen generate \
    --config configs/example_minimal.yaml \
    --out out/minimal.mid \
    --seed 42

echo ""

# Generate pop example
echo "2. Generating pop example..."
python -m iimgen generate \
    --config configs/example_pop_8bars.yaml \
    --out out/pop.mid \
    --seed 42 \
    --humanize

echo ""

# Evaluate
echo "3. Evaluating generated MIDI..."
python -m iimgen eval \
    --midi out/pop.mid \
    --report out/pop_report.json \
    --plan out/pop.json

echo ""
echo "=== Demo Complete ==="
echo "Check out/ directory for generated files"
