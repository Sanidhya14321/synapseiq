"""Compare two fixture receipts using their common sealed cases."""
import argparse
import json
from collections import Counter
from pathlib import Path


def compare(before, after):
    if before["source"] != after["source"] or before["suite_version"] != after["suite_version"]:
        raise ValueError("Both runs must use the same source and suite version")
    hashes = (before.get("suite_sha256"), after.get("suite_sha256"))
    if all(hashes) and hashes[0] != hashes[1]:
        raise ValueError("Both runs must use the same suite contents")
    before_cases = {(row["mode"], row["case_id"], row["tier"]): row for row in before["cases"]}
    after_cases = {(row["mode"], row["case_id"], row["tier"]): row for row in after["cases"]}
    if before_cases.keys() != after_cases.keys() or len(before_cases) != len(before["cases"]) or len(
        after_cases
    ) != len(after["cases"]):
        raise ValueError("Both runs must contain the same distinct mode, case and tier IDs")

    def summarize(keys):
        old, new = ([data[key] for key in keys] for data in (before_cases, after_cases))

        def failures(rows):
            return dict(Counter(
                row.get("failure_category") or ("successful_result_mismatch" if row["status"] in {"answer", "success"}
                                                else row["status"] or "unknown_status")
                for row in rows if not row["correct"]
            ))

        return {
            "before_correct": sum(row["correct"] for row in old),
            "after_correct": sum(row["correct"] for row in new),
            "total": len(keys),
            "before_failures": failures(old),
            "after_failures": failures(new),
            "newly_correct": [key[1] for key in keys if not before_cases[key]["correct"] and after_cases[key]["correct"]],
            "newly_wrong": [key[1] for key in keys if before_cases[key]["correct"] and not after_cases[key]["correct"]],
        }

    by_mode = {}
    for mode in sorted({key[0] for key in before_cases}):
        keys = sorted(key for key in before_cases if key[0] == mode)
        by_mode[mode] = summarize(keys)
        by_mode[mode]["tiers"] = {
            tier: summarize([key for key in keys if key[2] == tier])
            for tier in sorted({key[2] for key in keys})
        }
    return {"suite_version": before["suite_version"], "suite_hash_verified_on_both_runs": bool(all(hashes)),
            "source": before["source"], "by_mode": by_mode}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = compare(json.loads(args.before.read_text()), json.loads(args.after.read_text()))
    encoded = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(encoded)
    else:
        print(encoded, end="")


if __name__ == "__main__":
    main()
