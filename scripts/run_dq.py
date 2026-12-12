#!/usr/bin/env python3
"""Clean the raw ICIJ CSV files into data/processed without changing the source files."""

import argparse
import csv
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
from collections import Counter
from contextlib import closing
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT_DIR = ROOT / "data" / "raw"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "processed"
NAME_OUTPUT_COLUMNS = (
    "name_norm",
    "name_cluster_size",
    "potential_duplicate_name",
)
DATE_FORMATS = ("%Y-%m-%d", "%d-%b-%Y", "%d/%m/%Y")
LEGAL_SUFFIX = re.compile(
    r"(?:\s+|^)(?:limited|ltd\.?|llc|llp|incorporated|inc\.?|corp\.?|"
    r"corporation|s\.a\.?|sa|co\.?|company|holdings?)\s*$",
    re.IGNORECASE,
)


def normalize_name(value):
    """Return a comparison key without common legal suffixes or punctuation."""
    name = value.casefold()
    while True:
        shortened = LEGAL_SUFFIX.sub("", name).strip()
        if shortened == name:
            break
        name = shortened
    return re.sub(r"[^a-z0-9]+", " ", name).strip()


def clean_date(value):
    """Normalize supported dates, retaining unrecognized nonblank values."""
    value = value.strip()
    if not value:
        return value, False

    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(value, date_format).strftime("%Y-%m-%d"), False
        except ValueError:
            continue
    return value, True


def read_headers(input_path):
    with input_path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source)
        try:
            headers = next(reader)
        except StopIteration:
            raise ValueError("Input CSV is empty: {}".format(input_path))

    if not headers or any(not header.strip() for header in headers):
        raise ValueError("Input CSV has an empty column name: {}".format(input_path))
    if len(set(headers)) != len(headers):
        raise ValueError("Input CSV has duplicate column names: {}".format(input_path))
    if "name" in headers and any(column in headers for column in NAME_OUTPUT_COLUMNS):
        raise ValueError(
            "Input already contains one of the generated name columns: {}".format(
                input_path
            )
        )
    return headers


def normalized_row(row, headers, date_columns, invalid_dates):
    cleaned = {}
    for header in headers:
        value = row.get(header)
        value = "" if value is None else value.strip()
        if header in date_columns and value:
            value, invalid = clean_date(value)
            if invalid:
                invalid_dates[header] += 1
        cleaned[header] = value
    return cleaned


def process_file(input_path, output_dir):
    headers = read_headers(input_path)
    date_columns = {header for header in headers if "date" in header.casefold()}
    has_name = "name" in headers
    output_headers = list(headers)
    if has_name:
        output_headers.extend(NAME_OUTPUT_COLUMNS)

    output_path = output_dir / "cleaned_{}".format(input_path.name)
    if input_path.resolve() == output_path.resolve():
        raise ValueError("Input and output paths must be different: {}".format(input_path))

    invalid_dates = Counter()
    duplicate_rows = 0
    blank_rows = 0
    row_count = 0
    temporary_output = None

    with tempfile.TemporaryDirectory(prefix="panama_clean_") as temporary_dir:
        database_path = Path(temporary_dir) / "cleaning.sqlite3"
        with closing(sqlite3.connect(str(database_path))) as connection:
            connection.execute(
                "CREATE TABLE name_counts (name_norm TEXT PRIMARY KEY, count INTEGER NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE exact_rows (row_hash TEXT PRIMARY KEY, row_json TEXT NOT NULL)"
            )

            if has_name:
                with input_path.open("r", encoding="utf-8-sig", newline="") as source:
                    reader = csv.DictReader(source)
                    for row in reader:
                        if not row or all(value is None for value in row.values()):
                            continue
                        cleaned = normalized_row(row, headers, date_columns, Counter())
                        name_norm = normalize_name(cleaned["name"])
                        if not name_norm:
                            continue
                        connection.execute(
                            """
                            INSERT INTO name_counts (name_norm, count) VALUES (?, 1)
                            ON CONFLICT(name_norm) DO UPDATE SET count = count + 1
                            """,
                            (name_norm,),
                        )

            output_dir.mkdir(parents=True, exist_ok=True)
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=output_path.stem + "_",
                suffix=".tmp",
                dir=str(output_dir),
            )
            os.close(descriptor)
            temporary_output = Path(temporary_name)

            try:
                with input_path.open("r", encoding="utf-8-sig", newline="") as source:
                    reader = csv.DictReader(source)
                    with temporary_output.open(
                        "w", encoding="utf-8", newline=""
                    ) as destination:
                        writer = csv.DictWriter(
                            destination,
                            fieldnames=output_headers,
                            extrasaction="raise",
                        )
                        writer.writeheader()

                        for row in reader:
                            if not row or all(value is None for value in row.values()):
                                blank_rows += 1
                                continue
                            if None in row:
                                raise ValueError(
                                    "CSV row {} has more fields than its header".format(
                                        reader.line_num
                                    )
                                )

                            row_count += 1
                            cleaned = normalized_row(
                                row, headers, date_columns, invalid_dates
                            )
                            row_json = json.dumps(
                                [cleaned[header] for header in headers],
                                ensure_ascii=False,
                                separators=(",", ":"),
                            )
                            row_hash = hashlib.sha256(
                                row_json.encode("utf-8")
                            ).hexdigest()
                            existing = connection.execute(
                                "SELECT row_json FROM exact_rows WHERE row_hash = ?",
                                (row_hash,),
                            ).fetchone()
                            if existing is not None:
                                if existing[0] != row_json:
                                    raise RuntimeError(
                                        "Hash collision while checking exact duplicates"
                                    )
                                duplicate_rows += 1
                                continue
                            connection.execute(
                                "INSERT INTO exact_rows (row_hash, row_json) VALUES (?, ?)",
                                (row_hash, row_json),
                            )

                            output_row = dict(cleaned)
                            if has_name:
                                name_norm = normalize_name(cleaned["name"])
                                cluster = connection.execute(
                                    "SELECT count FROM name_counts WHERE name_norm = ?",
                                    (name_norm,),
                                ).fetchone()
                                cluster_size = cluster[0] if cluster else 0
                                output_row.update(
                                    {
                                        "name_norm": name_norm,
                                        "name_cluster_size": cluster_size,
                                        "potential_duplicate_name": (
                                            "true" if cluster_size > 1 else "false"
                                        ),
                                    }
                                )
                            writer.writerow(output_row)

                os.replace(str(temporary_output), str(output_path))
                temporary_output = None
            finally:
                if temporary_output is not None:
                    temporary_output.unlink(missing_ok=True)

    print(
        "{}: {:,} rows read, {:,} exact duplicates removed, "
        "{:,} blank rows skipped -> {}".format(
            input_path.name,
            row_count,
            duplicate_rows,
            blank_rows,
            output_path,
        )
    )
    for field in sorted(date_columns):
        invalid_count = invalid_dates[field]
        if invalid_count:
            print(
                "  {}: {:,} nonblank date values could not be parsed; "
                "original trimmed values were retained".format(field, invalid_count)
            )


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Trim and standardize raw ICIJ CSVs, remove exact duplicate rows, "
            "and flag repeated normalized names."
        )
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=DEFAULT_INPUT_DIR,
        help="Directory containing source CSV files (default: data/raw)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory for cleaned CSV files (default: data/processed)",
    )
    args = parser.parse_args()

    try:
        if not args.input_dir.is_dir():
            raise FileNotFoundError(
                "Input directory not found: {}".format(args.input_dir)
            )
        input_files = sorted(args.input_dir.glob("*.csv"))
        if not input_files:
            raise FileNotFoundError(
                "No CSV files found in {}".format(args.input_dir)
            )
        for input_path in input_files:
            process_file(input_path, args.output_dir)
    except (OSError, csv.Error, sqlite3.Error, ValueError, RuntimeError) as error:
        print("Error: {}".format(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
