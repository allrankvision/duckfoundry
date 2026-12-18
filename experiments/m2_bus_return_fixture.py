"""Supply observed standing and an explicitly synthetic descent to the C++ test."""

import gzip
import json
import sys


def emit(kind, row):
    print(
        kind,
        row["sample_us"],
        *row["fused_gravity"],
        *row["gyro_corrected"],
        *row["angles"],
    )


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        rows = json.load(f)["rows"]
        high = next(i for i, r in enumerate(rows) if r["posture_status"] == 258)
        start = high - 100 if "--late-rise" in sys.argv else high
        for i, row in enumerate(rows):
            if start <= i < high or row["posture_status"] == 258:
                emit(0, row)
    with gzip.open(sys.argv[2]) as f:
        rows, _, labels = json.load(f)
    start = next(i for i, label in enumerate(labels) if label["phase"] == "descending")
    for row in rows[start + 1 : start + 1250]:
        if row["source"] != "model":
            raise ValueError("expected model tail")
        emit(1, row)
