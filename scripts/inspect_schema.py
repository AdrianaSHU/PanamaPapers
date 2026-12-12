import csv
import glob
import os

RAW_DIR = "data/raw"
csv_files = sorted(glob.glob(os.path.join(RAW_DIR, "*.csv")))

if not csv_files:
    raise SystemExit("No CSV files found in data/raw/.")

for path in csv_files:
    fname = os.path.basename(path)
    size_mb = os.path.getsize(path) / (1024 * 1024)

    with open(path, "r", encoding="utf-8", errors="replace") as f:
        reader = csv.reader(f)
        headers = next(reader, [])
        samples = []
        row_count = 0
        for row in reader:
            row_count += 1
            if row_count <= 2:
                samples.append(row)

    print("=" * 70)
    print(f"FILE: {fname}  |  SIZE: {size_mb:.1f} MB  |  ROWS: {row_count:,}")
    print(f"COLUMNS ({len(headers)}): {headers}")
    for idx, s in enumerate(samples, 1):
        print(f"  Sample {idx}: {s[:6]}{' ...' if len(s) > 6 else ''}")
print("=" * 70)