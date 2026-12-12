# Panama Papers & ICIJ Offshore Leaks: Master Data Quality and Profiling

An exploratory Master Data Management (MDM) and data-quality project using the real-world ICIJ Offshore Leaks Database. Python scripts clean the source CSVs and build a SQLite star schema for analysis in Power BI. Jupyter notebooks profile the raw and processed data.

The project is about data quality, not allegations. Inclusion of a person or entity in the database does not imply illegal or improper conduct.

## Pipeline

1. [`scripts/run_dq.py`](scripts/run_dq.py) reads every CSV in `data/raw/` and writes cleaned copies named `cleaned_*.csv` to `data/processed/`. It leaves source files untouched, trims cell values, standardizes recognized date formats, removes exact duplicate rows, and adds normalized-name fields to files with a `name` column. Potential name matches are flagged for human review, never merged automatically.
2. [`scripts/build_star_schema.py`](scripts/build_star_schema.py) builds `data/processed/panama_star_schema.db` from the cleaned files. It contains two fact tables and conformed dimensions, and computes entity-level completeness measures and a weighted DQ score.

Raw source files, cleaned CSVs, SQLite databases, and scored exports are excluded from Git. Download the source data and run the pipeline locally after cloning.

## Star schema

The model is designed for the executive data-quality overview and entity-remediation use cases:

**Dimensions**

- `dim_node`: one row per unique node ID, with descriptive attributes.
- `dim_source`, `dim_jurisdiction`, and `dim_status`: source, jurisdiction, and status lookups.
- `dim_date`: calendar attributes used by role-playing date keys.
- `dim_relationship_type`: relationship categories.
- `dim_node_type` and `bridge_node_type`: node categories. A node ID may appear in more than one source node file, so the bridge retains all of its categories.

**Facts**

- `fact_entity_quality`: one row per cleaned entity. Stores completeness measures, duplicate-name indicators, quality-rule flags, and `dq_score`.
- `fact_relationship`: one row per cleaned relationship. Its source and target node keys both reference `dim_node`; unmatched endpoints, if any, map to the unknown node and are flagged.

The entity score is the weighted sum of five flags: unique normalized name (25 points), registration ID present (25), valid date ranges and chronology (20), core fields complete (15), and lifecycle/status consistent (15). A date rule checks the 1900-to-current-build-year range and date chronology; missing dates are handled by the completeness rule. Name clusters use the cleaned entity file across its source groups, so a name appearing in another leak can also trigger a possible-duplicate flag.

## Findings

The following figures were checked against the local cleaned files and generated star-schema database. They describe the data available when this README was prepared; results can change with a different ICIJ release or cleaning logic.

### Full entity dataset

| Check | Result |
| --- | ---: |
| Cleaned entity rows | 814,344 |
| Exact duplicate rows remaining | 0 |
| Duplicate entity `node_id` values | 0 |
| Records flagged for a possible normalized-name match | 158,242 |
| Non-empty date values that could not be parsed | 14 |
| Average DQ score across all sources | 77.88 |

Unparseable non-empty dates are retained for review, not silently replaced or dropped. The supplied draft listed 150,242 possible-name flags; the current cleaned entity file has **158,242**.

The five node CSVs contain 1,139 repeated node IDs across node categories. The star-schema builder merges those records when shared non-empty attributes agree and records all categories in `bridge_node_type`; conflicting attributes stop the build with an error.

### Panama Papers subset

The cleaned entity file contains 213,634 rows with `sourceID == "Panama Papers"`.

- All non-empty entity fields whose names contain `date` parsed as ISO dates (`YYYY-MM-DD`). `valid_until` is source metadata, not treated as a date.
- `company_type` and `dorm_date` are 100% empty; `note` is 99.99% empty.
- 213,569 records have an address, represented by 18,602 distinct address strings (about 11.5 records per distinct address).
- Date values parse, but some are suspicious: the earliest `struck_off_date` is `1001-04-01`; the earliest `inactivation_date` is `1930-11-30`, before the earliest `incorporation_date` (`1936-11-05`).

Current star-schema scores for this subset:

| Metric / rule | Result | Share |
| --- | ---: | ---: |
| Entities scored | 213,634 | 100.0% |
| Average DQ score | 87.08% | — |
| Records scoring 100% | 111,220 | 52.06% |
| Unique-name rule failed | 57,456 | 26.90% |
| Possible duplicate-name flag | 57,452 | 26.89% |
| Missing registration ID (`ibcRUC`) | 51,863 | 24.28% |
| Invalid/out-of-range dates | 34 | 0.02% |
| Lifecycle/status rule failed | 878 | 0.41% |
| Core fields incomplete | 830 | 0.39% |

The unique-name rule also fails four records without a usable normalized-name key; that is why its count differs slightly from the possible-duplicate-name flag. The score differs from earlier local scoring results because this version uses the current cleaner's name clusters across all source groups.

## Repository contents

```text
PanamaPapers/
├── data/
│   ├── raw/          # Downloaded ICIJ CSVs; not tracked
│   └── processed/    # Generated cleaned CSVs and SQLite database; not tracked
├── notebooks/
│   ├── 01_eda_profiling.ipynb
│   └── 02_processed_data_profiling.ipynb
├── scripts/
│   ├── build_star_schema.py
│   ├── inspect_schema.py
│   └── run_dq.py
└── README.md
```

The Power BI report is under development and is not tracked in this repository. Import the generated SQLite dimension and fact tables into Power BI; a SQLite ODBC driver may be required.

## Reproduce the analysis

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

Download the ICIJ CSV archive from the [Offshore Leaks Database](https://offshoreleaks.icij.org/pages/database) and extract the original CSV files into `data/raw/`.

### 3. Clean the CSVs and build the star schema

```bash
python scripts/run_dq.py
python scripts/build_star_schema.py
```

The cleaner writes `cleaned_*.csv` files to `data/processed/`. The builder then creates `data/processed/panama_star_schema.db`. Use `--help` on either script to see available path options. Generated data files are gitignored and must be created locally.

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
