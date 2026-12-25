"""Measure how often AquaGuard's risk category matches a water-quality expert.

Ask an expert to categorise sample readings without seeing AquaGuard's answer,
put them in a CSV with these columns, then run:

    python evaluate_risk.py data/expert_review.csv

Columns: ph, tds, turbidity, field_test, expert_level
  - leave a reading empty if it was not measured
  - field_test: none, bacteria, arsenic or fluoride
  - expert_level: high, medium, unflagged or unknown

data/expert_review_template.csv shows the format with three made-up rows.
"""
import csv
import sys
from collections import Counter

from aquaguard.risk import FIELD_TESTS, WATER_LEVELS, screen_water


def number(raw):
    raw = (raw or "").strip()
    return float(raw) if raw else None


def main(path):
    pairs = []
    with open(path, newline="", encoding="utf-8") as f:
        for i, row in enumerate(csv.DictReader(f), start=2):
            expert = (row.get("expert_level") or "").strip().lower()
            test = (row.get("field_test") or "none").strip().lower() or "none"
            if expert not in WATER_LEVELS or test not in FIELD_TESTS:
                print(f"Line {i}: skipped (check expert_level and field_test)")
                continue
            ours, _ = screen_water(number(row.get("ph")), number(row.get("tds")),
                                   number(row.get("turbidity")), test)
            pairs.append((expert, ours))
    if not pairs:
        sys.exit("No usable rows.")
    agree = sum(e == o for e, o in pairs)
    print(f"{agree} of {len(pairs)} categories match the expert ({agree / len(pairs):.0%}).\n")
    print("Expert -> AquaGuard (count)")
    for (e, o), n in sorted(Counter(pairs).items()):
        print(f"  {e:<10} -> {o:<10} {n}{'' if e == o else '   <- disagreement'}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
