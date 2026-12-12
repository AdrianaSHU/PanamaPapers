# Panama Papers & ICIJ Offshore Leaks: Master Data Quality and Profiling

An exploratory Master Data Management (MDM) and data-quality project using the real-world ICIJ Offshore Leaks Database. The repository contains Python cleaning tools and Jupyter notebooks for profiling schema completeness, standardizing dates, and flagging possible duplicate entity names for review.

The project is about data quality, not allegations. Inclusion of a person or entity in the database does not imply illegal or improper conduct.

## What the current pipeline does

[`scripts/run_dq.py`](scripts/run_dq.py) reads every CSV in `data/raw/` and writes a cleaned copy named `cleaned_*.csv` to `data/processed/`. It does not modify the source files. It trims cell values, standardizes recognized date formats, removes exact duplicate rows, and adds normalized-name fields to CSVs with a `name` column. Potential name matches are flagged for human review, never merged automatically.

**Scoring implementation note:** the current checked-in `run_dq.py` does not generate a persistent SQLite database or a record-level DQ score file. The scoring figures below came from a previous local SQLite scoring run; its database and CSV are not tracked, and those scores are not reproducible from the current checked-in scripts.

## Findings

The following cleaning results were checked against the local processed CSVs when this README was prepared. Results may change with a different ICIJ data release or cleaning logic.

### Full cleaned entity file

| Check | Result |
| --- | ---: |
| Entity rows | 814,344 |
| Exact duplicate rows remaining | 0 |
| Duplicate `node_id` values | 0 |
| Rows flagged for a possible normalized-name match | 158,242 |
| Non-empty entity date values that could not be parsed | 14 |

The 14 unparseable dates are retained for review; they are not silently replaced or dropped. The supplied draft said 150,242 name flags, but the current cleaned file contains **158,242**.

### Panama Papers subset

The cleaned entity file contains 213,634 rows with `sourceID == "Panama Papers"`.

- In this subset, all non-empty fields whose names contain `date` parsed as ISO dates (`YYYY-MM-DD`). `valid_until` is source metadata, not treated as a date field.
- `company_type` and `dorm_date` are 100% empty; `note` is 99.99% empty.
- 213,569 records have an address, represented by 18,602 distinct address strings (about 11.5 records per distinct address).
- Date outliers merit review: the earliest `struck_off_date` is `1001-04-01`; the earliest `inactivation_date` is `1930-11-30`, earlier than the earliest `incorporation_date` (`1936-11-05`).

### Previous local scoring snapshot

These are results from the prior SQLite scoring run for the Panama Papers subset, not outputs of the current checked-in pipeline:

| Metric / rule | Result | Share |
| --- | ---: | ---: |
| Entities scored | 213,634 | 100.0% |
| Average DQ score | 89.85% | — |
| Records scoring 100% | 132,425 | 62.0% |
| Missing registration ID (`ibcRUC`) | 51,863 | 24.28% |
| Near-duplicate name rule failed | 33,804 | 15.82% |
| Lifecycle/status rule failed | 878 | 0.41% |
| Core fields incomplete | 830 | 0.39% |
| Invalid/out-of-range dates | 34 | 0.02% |

The previous model used five weighted checks: unique normalized name (25 points), registration ID present (25), valid date ranges and chronology (20), core-field completeness (15), and lifecycle/status consistency (15). Its name-rule count differs from the current cleaner's `potential_duplicate_name` count because the two implementations use different normalization and scope.

## Repository contents

```text
PanamaPapers/
├── data/
│   ├── raw/          # Downloaded ICIJ CSVs; not tracked
│   └── processed/    # Generated cleaned/scored data; not tracked
├── notebooks/
│   ├── 01_eda_profiling.ipynb
│   └── 02_processed_data_profiling.ipynb
├── scripts/
│   ├── inspect_schema.py
│   └── run_dq.py
└── README.md
```

Power BI is a planned presentation layer; no `.pbix` dashboard is currently included. A future dashboard could include an executive quality overview and a data-steward review queue for name clusters.

## Reproduce the current cleaning and profiling

### 1. Set up the environment

From Git Bash on Windows, at the repository root:

```bash
py -m venv .venv
source .venv/Scripts/activate
python -m pip install --upgrade pip
python -m pip install pandas matplotlib jupyter ipykernel
python -m ipykernel install --user --name panama-papers --display-name "Python (Panama Papers)"
```

In VS Code, select **Python (Panama Papers)** as the notebook kernel.

### 2. Download the source data

Download the ICIJ CSV archive from the [Offshore Leaks Database](https://offshoreleaks.icij.org/pages/database) and extract the original CSV files into `data/raw/`. Raw and generated data files are excluded from Git, so they must be obtained separately after cloning.

### 3. Generate cleaned CSVs

```bash
python scripts/run_dq.py
```

The command processes all `*.csv` files in `data/raw/` and creates `cleaned_*.csv` files in `data/processed/`. Unparseable non-empty date values are reported and retained. Files with names also receive:

- `name_norm`: a normalized comparison key with common company suffixes and punctuation removed.
- `name_cluster_size`: number of source records sharing that key.
- `potential_duplicate_name`: `true` when the key is shared by more than one record.

These are review aids, not entity-resolution decisions. To customize paths, use `--input-dir` and `--output-dir`; run `python scripts/run_dq.py --help` for details.

### 4. Explore the data

- [`01_eda_profiling.ipynb`](notebooks/01_eda_profiling.ipynb) inventories the raw CSVs and profiles entities, including the `sourceID` distribution and Panama Papers subset.
- [`02_processed_data_profiling.ipynb`](notebooks/02_processed_data_profiling.ipynb) inventories cleaned files and profiles a selected processed CSV. Set `PROFILE_FILE` to choose a file and `SAMPLE_ROWS` to limit memory use for large files such as relationships.
- Run `python scripts/inspect_schema.py` from the repository root to print raw CSV schemas and sample records.

## Data source, license, and attribution

The ICIJ Offshore Leaks Database is licensed under the [Open Database License (ODbL) 1.0](http://opendatacommons.org/licenses/odbl/1.0/), and its contents are licensed under [Creative Commons Attribution-ShareAlike 3.0 (CC BY-SA 3.0)](http://creativecommons.org/licenses/by-sa/3.0/). Follow the applicable license terms when using or redistributing the database or its contents.

**Always cite the International Consortium of Investigative Journalists (ICIJ) when using this data.** Source: [ICIJ Offshore Leaks Database](https://offshoreleaks.icij.org/).

The data licenses above apply to the ICIJ database and its contents; this repository does not declare a separate license for its scripts or notebooks.

## Author

**Adriana Crainic** — Data Analyst & Operations Professional
