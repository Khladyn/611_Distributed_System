# Validates ocr_results.csv:
#   - every image appears exactly once and IDs are sequential
#   - character-level accuracy against dataset/labels.txt (spec requires >= 50%)
#
# Usage: python evaluate.py [ocr_results.csv] [dataset/labels.txt]

import csv
import sys
from difflib import SequenceMatcher


def main():
    results_path = sys.argv[1] if len(sys.argv) > 1 else "ocr_results.csv"
    labels_path = sys.argv[2] if len(sys.argv) > 2 else "dataset/labels.txt"

    with open(labels_path, encoding="utf-8") as f:
        labels = {r["filename"]: r["word"] for r in csv.DictReader(f)}
    with open(results_path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    names = [r["image_filename"] for r in rows]
    ids = [int(r["ID"]) for r in rows]
    dupes = sorted({n for n in names if names.count(n) > 1})
    missing = sorted(set(labels) - set(names))
    unexpected = sorted(set(names) - set(labels))

    matched = total = exact = 0
    for r in rows:
        truth = labels.get(r["image_filename"])
        if truth is None:
            continue
        pred = r["extracted_text"].strip().lower()
        blocks = SequenceMatcher(None, truth.lower(), pred).get_matching_blocks()
        matched += sum(b.size for b in blocks)
        total += len(truth)
        exact += pred == truth.lower()

    print(f"Rows               : {len(rows)}")
    print(f"Sequential IDs     : {ids == list(range(1, len(rows) + 1))}")
    print(f"Duplicates         : {dupes or 'none'}")
    print(f"Missing            : {missing or 'none'}")
    print(f"Unexpected         : {unexpected or 'none'}")
    print(f"Exact word matches : {exact}/{len(labels)}")
    print(f"Char accuracy      : {matched / max(total, 1):.1%} (required >= 50%)")


if __name__ == "__main__":
    main()
