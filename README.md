# Panama Papers Data Profiling

Exploratory data profiling and data-quality tools for the ICIJ Offshore Leaks Database. The scripts and notebooks help inspect the source CSVs, create cleaned working copies, and review data-quality issues. They do not establish wrongdoing by any person or organization named in the database.

## Data and attribution

The source data is not included in this repository. Download the relevant CSV files from the [ICIJ Offshore Leaks Database](https://offshoreleaks.icij.org/) and place them in `data/raw/`. The cleaner expects the original CSV filenames, including `nodes-entities.csv` and `relationships.csv`.

The ICIJ Offshore Leaks Database is licensed under the [Open Database License (ODbL) 1.0](http://opendatacommons.org/licenses/odbl/1.0/), and its contents are licensed under [Creative Commons Attribution-ShareAlike 3.0 (CC BY-SA 3.0)](http://creativecommons.org/licenses/by-sa/3.0/). Follow the applicable license terms when using or redistributing the database or its contents.

**Always cite the International Consortium of Investigative Journalists (ICIJ) when using this data.** Refer to the ICIJ Offshore Leaks Database as the source.

These notices describe the licenses for the ICIJ database and its contents. This repository does not declare a separate license for its scripts or notebooks.

## Setup

From Git Bash on Windows, at the repository root:

```bash
py -m venv .venv
source .venv/Scripts/activate
python -m pip install --upgrade pip
python -m pip install pandas matplotlib jupyter ipykernel
python -m ipykernel install --user --name panama-papers --display-name "Python (Panama Papers)"
```

In VS Code, select the **Python (Panama Papers)** kernel for the notebooks.

## Prepare cleaned data

With the source CSVs in `data/raw/`, run:

```bash
python scripts/run_dq.py
```

The cleaner processes every CSV in `data/raw/` and writes `cleaned_*.csv` files to `data/processed/`. It leaves the source files untouched, trims cell values, standardizes recognized date fields, removes exact duplicate rows, and reports unparseable date values while retaining them. Files with a `name` column also receive `name_norm`, `name_cluster_size`, and `potential_duplicate_name` fields. Name flags are possible matches for review, not automatic entity merges.

Raw source files and generated processed datasets are excluded from Git. You will need to download the source data again in a fresh clone before running the scripts or notebooks.

## Notebooks and scripts

- [`notebooks/01_eda_profiling.ipynb`](notebooks/01_eda_profiling.ipynb) inventories the raw CSVs and profiles entity records, focusing on the Panama Papers source.
- [`notebooks/02_processed_data_profiling.ipynb`](notebooks/02_processed_data_profiling.ipynb) inventories the cleaned CSVs and profiles one selected processed file. Run the cleaner first. Set `PROFILE_FILE` to choose another file; use `SAMPLE_ROWS` to limit memory use for large files such as relationships.
- [`scripts/run_dq.py`](scripts/run_dq.py) creates cleaned working copies from all raw CSVs.
- [`scripts/inspect_schema.py`](scripts/inspect_schema.py) prints raw CSV schemas and sample records.

Run the schema inspection from the repository root:

```bash
python scripts/inspect_schema.py
```
