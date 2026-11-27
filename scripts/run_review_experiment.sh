#!/usr/bin/env bash
# Reviewer model experiment, with the REAL services (costs money). It asks
# before spending anything. It never reads .env itself.
#
#   bash scripts/run_review_experiment.sh compare  # same candidates, 3 reviewers
#   bash scripts/run_review_experiment.sh c        # full test, other generator
#
# Output goes to experiment/ (not versioned). Nothing there is overwritten.
set -u -o pipefail

cd "$(dirname "$0")/.." || exit 1

DOCUMENT=2
QUESTIONS=5
SEED=7
SUMMARY=experiment/summary.md

case "${1:-}" in
  compare)
    cost="Generator gpt-5.6-luna on ${QUESTIONS} chunks; reviewers 5.6-luna,
6.1-terra and 6.1-sol on the same candidates.
Expected about \$0.043, at most about \$0.40. Saves nothing, no daily limit."
    options=(
      --generation-model gpt-5.6-luna --generation-prices 0.20,1.20
      --compare-reviewers gpt-5.6-luna:0.20,1.20
      gpt-6.1-terra:1.00,5.00 gpt-6.1-sol:2.00,10.00
    )
    ;;
  c)
    cost="Run C: generator gpt-6-luna, reviewer gpt-6.1-terra, full test.
Expected about \$0.017, at most about \$0.39.
Uses up to ${QUESTIONS} questions of today's limit; they stay in the account."
    options=(
      --generation-model gpt-6-luna --generation-prices 0.10,0.50
      --review-model gpt-6.1-terra --review-prices 1.00,5.00
    )
    ;;
  *)
    echo "Usage: bash scripts/run_review_experiment.sh compare|c"
    exit 2
    ;;
esac

output="experiment/$1.txt"

if [ -e "$output" ]; then
  echo "$output already exists. Move it away to run this again."
  exit 1
fi

echo "$cost"
read -r -p "Type yes to run: " answer

if [ "$answer" != "yes" ]; then
  echo "Nothing was run."
  exit 0
fi

mkdir -p experiment

python -u scripts/check_generation.py \
  --document "$DOCUMENT" --questions "$QUESTIONS" --seed "$SEED" \
  --summary-file "$SUMMARY" "${options[@]}" 2>&1 | tee "$output"
status=$?

if [ "$status" -ne 0 ]; then
  printf -- '- `%s` ended with exit code %s: see %s\n\n' \
    "$1" "$status" "$output" >> "$SUMMARY"
fi

echo "Output: $output | Summary: $SUMMARY"
exit "$status"
