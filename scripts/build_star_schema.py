#!/usr/bin/env python3
"""Build a Power BI-ready SQLite star schema from cleaned ICIJ CSV files."""

import argparse
import csv
from contextlib import closing
from datetime import date, datetime, timezone
import os
from pathlib import Path
import sqlite3
import sys
import tempfile


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT_DIR = ROOT / "data" / "processed"
DEFAULT_OUTPUT = DEFAULT_INPUT_DIR / "panama_star_schema.db"
NODE_FILE_PREFIX = "cleaned_nodes-"
ENTITY_FILE = "cleaned_nodes-entities.csv"
RELATIONSHIP_FILE = "cleaned_relationships.csv"
GENERATED_NAME_COLUMNS = {
    "name_norm",
    "name_cluster_size",
    "potential_duplicate_name",
}
DATE_MIN_YEAR = 1900
SCORE_WEIGHTS = {
    "unique_name": 25,
    "has_registration_id": 25,
    "valid_dates": 20,
    "core_fields_complete": 15,
    "clean_lifecycle": 15,
}

SCHEMA = """
CREATE TABLE dim_date (
    date_key INTEGER PRIMARY KEY,
    full_date TEXT UNIQUE,
    year INTEGER NOT NULL,
    quarter INTEGER NOT NULL,
    month INTEGER NOT NULL,
    day INTEGER NOT NULL,
    weekday INTEGER NOT NULL
);

CREATE TABLE dim_source (
    source_key INTEGER PRIMARY KEY,
    source_id TEXT NOT NULL UNIQUE
);

CREATE TABLE dim_jurisdiction (
    jurisdiction_key INTEGER PRIMARY KEY,
    jurisdiction TEXT NOT NULL,
    jurisdiction_description TEXT NOT NULL,
    UNIQUE (jurisdiction, jurisdiction_description)
);

CREATE TABLE dim_status (
    status_key INTEGER PRIMARY KEY,
    status TEXT NOT NULL UNIQUE
);

CREATE TABLE dim_relationship_type (
    relationship_type_key INTEGER PRIMARY KEY,
    relationship_type TEXT NOT NULL UNIQUE
);

CREATE TABLE dim_node_type (
    node_type_key INTEGER PRIMARY KEY,
    node_type TEXT NOT NULL UNIQUE
);

CREATE TABLE dim_node (
    node_key INTEGER PRIMARY KEY,
    node_id TEXT NOT NULL UNIQUE,
    node_type TEXT NOT NULL,
    name TEXT,
    original_name TEXT,
    former_name TEXT,
    record_type TEXT,
    company_type TEXT,
    jurisdiction TEXT,
    jurisdiction_description TEXT,
    countries TEXT,
    country_codes TEXT,
    address TEXT,
    source_id TEXT NOT NULL,
    status TEXT NOT NULL,
    registration_id TEXT,
    name_norm TEXT,
    name_cluster_size INTEGER NOT NULL DEFAULT 0,
    potential_duplicate_name INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE bridge_node_type (
    node_key INTEGER NOT NULL REFERENCES dim_node(node_key),
    node_type_key INTEGER NOT NULL REFERENCES dim_node_type(node_type_key),
    PRIMARY KEY (node_key, node_type_key)
);

CREATE TABLE fact_entity_quality (
    node_key INTEGER PRIMARY KEY REFERENCES dim_node(node_key),
    source_key INTEGER NOT NULL REFERENCES dim_source(source_key),
    jurisdiction_key INTEGER NOT NULL REFERENCES dim_jurisdiction(jurisdiction_key),
    status_key INTEGER NOT NULL REFERENCES dim_status(status_key),
    incorporation_date_key INTEGER NOT NULL REFERENCES dim_date(date_key),
    inactivation_date_key INTEGER NOT NULL REFERENCES dim_date(date_key),
    struck_off_date_key INTEGER NOT NULL REFERENCES dim_date(date_key),
    dorm_date_key INTEGER NOT NULL REFERENCES dim_date(date_key),
    record_count INTEGER NOT NULL,
    populated_field_count INTEGER NOT NULL,
    total_field_count INTEGER NOT NULL,
    completeness_pct REAL NOT NULL,
    name_cluster_size INTEGER NOT NULL,
    potential_duplicate_name INTEGER NOT NULL,
    flag_unique_name INTEGER NOT NULL,
    flag_has_registration_id INTEGER NOT NULL,
    flag_valid_dates INTEGER NOT NULL,
    flag_core_fields_complete INTEGER NOT NULL,
    flag_clean_lifecycle INTEGER NOT NULL,
    dq_score INTEGER NOT NULL
);

CREATE TABLE fact_relationship (
    relationship_key INTEGER PRIMARY KEY,
    source_node_key INTEGER NOT NULL REFERENCES dim_node(node_key),
    target_node_key INTEGER NOT NULL REFERENCES dim_node(node_key),
    source_key INTEGER NOT NULL REFERENCES dim_source(source_key),
    status_key INTEGER NOT NULL REFERENCES dim_status(status_key),
    relationship_type_key INTEGER NOT NULL REFERENCES dim_relationship_type(relationship_type_key),
    start_date_key INTEGER NOT NULL REFERENCES dim_date(date_key),
    end_date_key INTEGER NOT NULL REFERENCES dim_date(date_key),
    link TEXT,
    relationship_count INTEGER NOT NULL,
    source_node_unmatched INTEGER NOT NULL,
    target_node_unmatched INTEGER NOT NULL
);

CREATE TABLE model_metadata (
    metadata_key TEXT PRIMARY KEY,
    metadata_value TEXT NOT NULL
);
"""


def text_value(row, field):
    value = row.get(field)
    return "" if value is None else value.strip()


def dimension_value(value):
    return value.strip() or "(Unknown)"


def get_simple_dimension_key(connection, cache, table, key_column, value_column, value):
    value = dimension_value(value)
    if value not in cache:
        connection.execute(
            "INSERT OR IGNORE INTO {} ({}) VALUES (?)".format(table, value_column),
            (value,),
        )
        key = connection.execute(
            "SELECT {} FROM {} WHERE {} = ?".format(
                key_column, table, value_column
            ),
            (value,),
        ).fetchone()
        cache[value] = key[0]
    return cache[value]


def get_jurisdiction_key(connection, cache, jurisdiction, description):
    jurisdiction = dimension_value(jurisdiction)
    description = dimension_value(description)
    pair = (jurisdiction, description)
    if pair not in cache:
        connection.execute(
            """
            INSERT OR IGNORE INTO dim_jurisdiction
                (jurisdiction, jurisdiction_description)
            VALUES (?, ?)
            """,
            pair,
        )
        key = connection.execute(
            """
            SELECT jurisdiction_key FROM dim_jurisdiction
            WHERE jurisdiction = ? AND jurisdiction_description = ?
            """,
            pair,
        ).fetchone()
        cache[pair] = key[0]
    return cache[pair]


def parse_iso_date(value):
    value = value.strip()
    if not value:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


def get_date_key(connection, cache, value):
    parsed = parse_iso_date(value)
    if parsed is None:
        return 0

    date_key = parsed.year * 10000 + parsed.month * 100 + parsed.day
    if date_key not in cache:
        connection.execute(
            """
            INSERT OR IGNORE INTO dim_date
                (date_key, full_date, year, quarter, month, day, weekday)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                date_key,
                parsed.isoformat(),
                parsed.year,
                (parsed.month - 1) // 3 + 1,
                parsed.month,
                parsed.day,
                parsed.isoweekday(),
            ),
        )
        cache[date_key] = date_key
    return date_key


def seed_unknown_members(connection, caches):
    connection.executemany(
        "INSERT INTO dim_date VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(0, None, 0, 0, 0, 0, 0)],
    )
    connection.execute(
        "INSERT INTO dim_source (source_key, source_id) VALUES (0, '(Unknown)')"
    )
    connection.execute(
        """
        INSERT INTO dim_jurisdiction
            (jurisdiction_key, jurisdiction, jurisdiction_description)
        VALUES (0, '(Unknown)', '(Unknown)')
        """
    )
    connection.execute(
        "INSERT INTO dim_status (status_key, status) VALUES (0, '(Unknown)')"
    )
    connection.execute(
        """
        INSERT INTO dim_relationship_type (relationship_type_key, relationship_type)
        VALUES (0, '(Unknown)')
        """
    )
    connection.execute(
        """
        INSERT INTO dim_node
            (node_key, node_id, node_type, source_id, status)
        VALUES (0, '__UNKNOWN__', 'unknown', '(Unknown)', '(Unknown)')
        """
    )
    connection.execute(
        "INSERT INTO dim_node_type (node_type_key, node_type) VALUES (0, 'unknown')"
    )
    connection.execute(
        "INSERT INTO bridge_node_type (node_key, node_type_key) VALUES (0, 0)"
    )
    caches["source"]["(Unknown)"] = 0
    caches["status"]["(Unknown)"] = 0
    caches["jurisdiction"][("(Unknown)", "(Unknown)")] = 0
    caches["relationship_type"]["(Unknown)"] = 0
    caches["node_type"]["unknown"] = 0
    caches["date"][0] = 0


def build_entity_fact(connection, row, source_headers, dimensions, max_date_year):
    source_key = get_simple_dimension_key(
        connection, dimensions["source"], "dim_source", "source_key", "source_id",
        text_value(row, "sourceID"),
    )
    jurisdiction_key = get_jurisdiction_key(
        connection,
        dimensions["jurisdiction"],
        text_value(row, "jurisdiction"),
        text_value(row, "jurisdiction_description"),
    )
    status_key = get_simple_dimension_key(
        connection, dimensions["status"], "dim_status", "status_key", "status",
        text_value(row, "status"),
    )

    date_fields = [
        "incorporation_date",
        "inactivation_date",
        "struck_off_date",
        "dorm_date",
    ]
    date_keys = [
        get_date_key(connection, dimensions["date"], text_value(row, field))
        for field in date_fields
    ]

    parsed_dates = {}
    dates_valid = True
    for field in date_fields:
        value = text_value(row, field)
        parsed = parse_iso_date(value) if value else None
        if value and (
            parsed is None
            or parsed.year < DATE_MIN_YEAR
            or parsed.year > max_date_year
        ):
            dates_valid = False
        parsed_dates[field] = parsed

    incorporated = parsed_dates["incorporation_date"]
    for later_field in ("inactivation_date", "struck_off_date"):
        later_date = parsed_dates[later_field]
        if incorporated and later_date and later_date < incorporated:
            dates_valid = False

    name_norm = text_value(row, "name_norm")
    try:
        cluster_size = int(text_value(row, "name_cluster_size") or 0)
    except ValueError as error:
        raise ValueError(
            "Invalid name_cluster_size for node_id {}".format(text_value(row, "node_id"))
        ) from error
    potential_duplicate = text_value(row, "potential_duplicate_name").casefold() in {
        "1",
        "true",
        "yes",
    }

    unique_name = bool(name_norm) and cluster_size == 1
    has_registration_id = bool(text_value(row, "ibcRUC"))
    core_fields_complete = all(
        text_value(row, field)
        for field in ("name", "countries", "address", "incorporation_date", "status")
    )
    status = text_value(row, "status").casefold()
    clean_lifecycle = status != "trash company" and not (
        status == "active" and text_value(row, "struck_off_date")
    )

    populated = sum(bool(text_value(row, field)) for field in source_headers)
    total = len(source_headers)
    completeness = round(populated * 100.0 / total, 2) if total else 0.0
    score = (
        int(unique_name) * SCORE_WEIGHTS["unique_name"]
        + int(has_registration_id) * SCORE_WEIGHTS["has_registration_id"]
        + int(dates_valid) * SCORE_WEIGHTS["valid_dates"]
        + int(core_fields_complete) * SCORE_WEIGHTS["core_fields_complete"]
        + int(clean_lifecycle) * SCORE_WEIGHTS["clean_lifecycle"]
    )

    return (
        source_key,
        jurisdiction_key,
        status_key,
        *date_keys,
        1,
        populated,
        total,
        completeness,
        cluster_size,
        int(potential_duplicate),
        int(unique_name),
        int(has_registration_id),
        int(dates_valid),
        int(core_fields_complete),
        int(clean_lifecycle),
        score,
    )


def load_node_dimensions(connection, node_files, node_index, dimensions, max_date_year):
    entity_count = 0
    node_count = 0
    duplicate_node_records = 0
    fact_batch = []

    for input_path in node_files:
        node_type = input_path.stem[len(NODE_FILE_PREFIX) :]
        with input_path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            headers = reader.fieldnames or []
            if "node_id" not in headers:
                raise ValueError("{} is missing the node_id column".format(input_path))
            if node_type == "entities":
                missing = {"sourceID", "name", "name_norm", "name_cluster_size"} - set(
                    headers
                )
                if missing:
                    raise ValueError(
                        "{} is missing required entity columns: {}".format(
                            input_path, ", ".join(sorted(missing))
                        )
                    )
                source_headers = [
                    field for field in headers if field not in GENERATED_NAME_COLUMNS
                ]

            for row in reader:
                if None in row:
                    raise ValueError(
                        "{} row {} has more fields than its header".format(
                            input_path, reader.line_num
                        )
                    )
                node_id = text_value(row, "node_id")
                if not node_id:
                    raise ValueError(
                        "{} row {} has a blank node_id".format(
                            input_path, reader.line_num
                        )
                    )
                source_id = dimension_value(text_value(row, "sourceID"))
                status = dimension_value(text_value(row, "status"))
                jurisdiction = dimension_value(text_value(row, "jurisdiction"))
                jurisdiction_description = dimension_value(
                    text_value(row, "jurisdiction_description")
                )
                source_key = get_simple_dimension_key(
                    connection,
                    dimensions["source"],
                    "dim_source",
                    "source_key",
                    "source_id",
                    source_id,
                )
                get_simple_dimension_key(
                    connection,
                    dimensions["status"],
                    "dim_status",
                    "status_key",
                    "status",
                    status,
                )
                get_jurisdiction_key(
                    connection,
                    dimensions["jurisdiction"],
                    jurisdiction,
                    jurisdiction_description,
                )

                node_type_key = get_simple_dimension_key(
                    connection,
                    dimensions["node_type"],
                    "dim_node_type",
                    "node_type_key",
                    "node_type",
                    node_type,
                )
                try:
                    cluster_size = int(text_value(row, "name_cluster_size") or 0)
                except ValueError as error:
                    raise ValueError(
                        "Invalid name_cluster_size for node_id {}".format(node_id)
                    ) from error
                name_flag = text_value(row, "potential_duplicate_name").casefold() in {
                    "1",
                    "true",
                    "yes",
                }

                node_key = node_index.get(node_id)
                if node_key is None:
                    node_key = len(node_index)
                    connection.execute(
                        """
                        INSERT INTO dim_node (
                            node_key, node_id, node_type, name, original_name, former_name,
                            record_type, company_type, jurisdiction, jurisdiction_description,
                            countries, country_codes, address, source_id, status, registration_id,
                            name_norm, name_cluster_size, potential_duplicate_name
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            node_key,
                            node_id,
                            node_type,
                            text_value(row, "name") or None,
                            text_value(row, "original_name") or None,
                            text_value(row, "former_name") or None,
                            text_value(row, "type") or None,
                            text_value(row, "company_type") or None,
                            text_value(row, "jurisdiction") or None,
                            text_value(row, "jurisdiction_description") or None,
                            text_value(row, "countries") or None,
                            text_value(row, "country_codes") or None,
                            text_value(row, "address") or None,
                            source_id,
                            status,
                            text_value(row, "ibcRUC") or None,
                            text_value(row, "name_norm") or None,
                            cluster_size,
                            int(name_flag),
                        ),
                    )
                    node_index[node_id] = node_key
                    node_count += 1
                else:
                    merge_node_record(
                        connection, node_key, node_id, row, cluster_size, name_flag
                    )
                    duplicate_node_records += 1

                connection.execute(
                    "UPDATE dim_node SET node_type = 'multiple' WHERE node_key = ? "
                    "AND node_type <> ?",
                    (node_key, node_type),
                )
                connection.execute(
                    "INSERT OR IGNORE INTO bridge_node_type (node_key, node_type_key) "
                    "VALUES (?, ?)",
                    (node_key, node_type_key),
                )

                if node_type == "entities":
                    entity_count += 1
                    fact_values = build_entity_fact(
                        connection, row, source_headers, dimensions, max_date_year
                    )
                    fact_batch.append((node_key, *fact_values))
                    if len(fact_batch) >= 5000:
                        connection.executemany(
                            """
                            INSERT INTO fact_entity_quality (
                                node_key, source_key, jurisdiction_key, status_key,
                                incorporation_date_key, inactivation_date_key,
                                struck_off_date_key, dorm_date_key, record_count,
                                populated_field_count, total_field_count, completeness_pct,
                                name_cluster_size, potential_duplicate_name,
                                flag_unique_name, flag_has_registration_id, flag_valid_dates,
                                flag_core_fields_complete, flag_clean_lifecycle, dq_score
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            fact_batch,
                        )
                        fact_batch.clear()

    if fact_batch:
        connection.executemany(
            """
            INSERT INTO fact_entity_quality (
                node_key, source_key, jurisdiction_key, status_key,
                incorporation_date_key, inactivation_date_key,
                struck_off_date_key, dorm_date_key, record_count,
                populated_field_count, total_field_count, completeness_pct,
                name_cluster_size, potential_duplicate_name,
                flag_unique_name, flag_has_registration_id, flag_valid_dates,
                flag_core_fields_complete, flag_clean_lifecycle, dq_score
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            fact_batch,
        )

    return node_count, entity_count, duplicate_node_records


def merge_node_record(connection, node_key, node_id, row, cluster_size, name_flag):
    columns = {
        "name": "name",
        "original_name": "original_name",
        "former_name": "former_name",
        "record_type": "type",
        "company_type": "company_type",
        "jurisdiction": "jurisdiction",
        "jurisdiction_description": "jurisdiction_description",
        "countries": "countries",
        "country_codes": "country_codes",
        "address": "address",
        "source_id": "sourceID",
        "status": "status",
        "registration_id": "ibcRUC",
        "name_norm": "name_norm",
    }
    existing = connection.execute(
        "SELECT {} FROM dim_node WHERE node_key = ?".format(
            ", ".join(columns)
        ),
        (node_key,),
    ).fetchone()
    updates = {}
    for (column, field), current in zip(columns.items(), existing):
        incoming = text_value(row, field)
        if not incoming:
            continue
        if current in (None, "", "(Unknown)"):
            updates[column] = incoming
        elif current != incoming:
            raise ValueError(
                "Conflicting {} values for repeated node_id {}".format(column, node_id)
            )

    current_cluster_size = connection.execute(
        "SELECT name_cluster_size FROM dim_node WHERE node_key = ?", (node_key,)
    ).fetchone()[0]
    updates["name_cluster_size"] = max(current_cluster_size, cluster_size)
    if name_flag:
        updates["potential_duplicate_name"] = 1

    if updates:
        assignments = ", ".join("{} = ?".format(column) for column in updates)
        connection.execute(
            "UPDATE dim_node SET {} WHERE node_key = ?".format(assignments),
            (*updates.values(), node_key),
        )


def load_relationship_fact(connection, input_path, node_index, dimensions):
    relationship_count = 0
    unmatched_source_nodes = 0
    unmatched_target_nodes = 0
    fact_batch = []

    with input_path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        required = {
            "node_id_start",
            "node_id_end",
            "rel_type",
            "sourceID",
            "status",
            "start_date",
            "end_date",
        }
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(
                "{} is missing required relationship columns: {}".format(
                    input_path, ", ".join(sorted(missing))
                )
            )

        for row in reader:
            if None in row:
                raise ValueError(
                    "{} row {} has more fields than its header".format(
                        input_path, reader.line_num
                    )
                )
            source_id = text_value(row, "node_id_start")
            target_id = text_value(row, "node_id_end")
            source_node_key = node_index.get(source_id, 0)
            target_node_key = node_index.get(target_id, 0)
            source_unmatched = source_node_key == 0
            target_unmatched = target_node_key == 0
            unmatched_source_nodes += int(source_unmatched)
            unmatched_target_nodes += int(target_unmatched)

            source_key = get_simple_dimension_key(
                connection,
                dimensions["source"],
                "dim_source",
                "source_key",
                "source_id",
                text_value(row, "sourceID"),
            )
            status_key = get_simple_dimension_key(
                connection,
                dimensions["status"],
                "dim_status",
                "status_key",
                "status",
                text_value(row, "status"),
            )
            relationship_type_key = get_simple_dimension_key(
                connection,
                dimensions["relationship_type"],
                "dim_relationship_type",
                "relationship_type_key",
                "relationship_type",
                text_value(row, "rel_type"),
            )
            start_date_key = get_date_key(
                connection, dimensions["date"], text_value(row, "start_date")
            )
            end_date_key = get_date_key(
                connection, dimensions["date"], text_value(row, "end_date")
            )

            fact_batch.append(
                (
                    source_node_key,
                    target_node_key,
                    source_key,
                    status_key,
                    relationship_type_key,
                    start_date_key,
                    end_date_key,
                    text_value(row, "link") or None,
                    1,
                    int(source_unmatched),
                    int(target_unmatched),
                )
            )
            relationship_count += 1
            if len(fact_batch) >= 5000:
                connection.executemany(
                    """
                    INSERT INTO fact_relationship (
                        source_node_key, target_node_key, source_key, status_key,
                        relationship_type_key, start_date_key, end_date_key, link,
                        relationship_count, source_node_unmatched, target_node_unmatched
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    fact_batch,
                )
                fact_batch.clear()

    if fact_batch:
        connection.executemany(
            """
            INSERT INTO fact_relationship (
                source_node_key, target_node_key, source_key, status_key,
                relationship_type_key, start_date_key, end_date_key, link,
                relationship_count, source_node_unmatched, target_node_unmatched
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            fact_batch,
        )

    return relationship_count, unmatched_source_nodes, unmatched_target_nodes


def build_star_schema(input_dir, output_path):
    if not input_dir.is_dir():
        raise FileNotFoundError("Processed data directory not found: {}".format(input_dir))

    entity_path = input_dir / ENTITY_FILE
    relationship_path = input_dir / RELATIONSHIP_FILE
    if not entity_path.is_file():
        raise FileNotFoundError(
            "Missing {}. Run scripts/run_dq.py first.".format(entity_path)
        )
    if not relationship_path.is_file():
        raise FileNotFoundError(
            "Missing {}. Run scripts/run_dq.py first.".format(relationship_path)
        )

    node_files = sorted(input_dir.glob("{}*.csv".format(NODE_FILE_PREFIX)))
    if entity_path not in node_files:
        raise FileNotFoundError("No cleaned node CSV files found in {}".format(input_dir))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_directory = tempfile.TemporaryDirectory(
        prefix="star_schema_", dir=str(output_path.parent)
    )
    temporary_path = Path(temporary_directory.name) / output_path.name
    dimensions = {
        "source": {"(Unknown)": 0},
        "jurisdiction": {("(Unknown)", "(Unknown)"): 0},
        "status": {"(Unknown)": 0},
        "relationship_type": {"(Unknown)": 0},
        "node_type": {"unknown": 0},
        "date": {0: 0},
    }
    node_index = {"__UNKNOWN__": 0}
    max_date_year = date.today().year

    try:
        with closing(sqlite3.connect(str(temporary_path))) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA journal_mode = OFF")
            connection.execute("PRAGMA synchronous = OFF")
            connection.execute("PRAGMA temp_store = MEMORY")
            connection.executescript(SCHEMA)
            connection.execute("BEGIN")
            seed_unknown_members(connection, dimensions)

            node_count, entity_count, duplicate_node_records = load_node_dimensions(
                connection, node_files, node_index, dimensions, max_date_year
            )
            (
                relationship_count,
                unmatched_source_nodes,
                unmatched_target_nodes,
            ) = load_relationship_fact(
                connection, relationship_path, node_index, dimensions
            )

            connection.executemany(
                "INSERT INTO model_metadata (metadata_key, metadata_value) VALUES (?, ?)",
                [
                    ("schema_version", "1"),
                    ("built_at_utc", datetime.now(timezone.utc).isoformat()),
                    ("entity_fact_grain", "One row per cleaned entity record"),
                    ("relationship_fact_grain", "One row per cleaned relationship record"),
                    ("node_type_bridge_grain", "One row per node_id and source node type"),
                    ("dq_score_weights", str(SCORE_WEIGHTS)),
                    ("date_rule_min_year", str(DATE_MIN_YEAR)),
                    ("date_rule_max_year", str(max_date_year)),
                ],
            )

            connection.executescript(
                """
                CREATE INDEX idx_dim_node_name_norm ON dim_node(name_norm);
                CREATE INDEX idx_dim_node_type ON dim_node(node_type);
                CREATE INDEX idx_fact_entity_source ON fact_entity_quality(source_key);
                CREATE INDEX idx_fact_entity_jurisdiction
                    ON fact_entity_quality(jurisdiction_key);
                CREATE INDEX idx_fact_entity_score ON fact_entity_quality(dq_score);
                CREATE INDEX idx_fact_entity_duplicate_flag
                    ON fact_entity_quality(potential_duplicate_name);
                CREATE INDEX idx_fact_relationship_source
                    ON fact_relationship(source_key);
                CREATE INDEX idx_fact_relationship_type
                    ON fact_relationship(relationship_type_key);
                CREATE INDEX idx_fact_relationship_nodes
                    ON fact_relationship(source_node_key, target_node_key);
                """
            )
            connection.commit()

            violations = connection.execute("PRAGMA foreign_key_check").fetchone()
            if violations:
                raise RuntimeError(
                    "Star schema contains a foreign-key violation: {}".format(violations)
                )

            average_score = connection.execute(
                "SELECT ROUND(AVG(dq_score), 2) FROM fact_entity_quality"
            ).fetchone()[0]

        os.replace(str(temporary_path), str(output_path))
    finally:
        temporary_directory.cleanup()

    print("Star schema saved to: {}".format(output_path))
    print("Nodes loaded: {:,}".format(node_count))
    print(
        "Repeated node records merged across source files: {:,}".format(
            duplicate_node_records
        )
    )
    print("Entity quality facts: {:,}".format(entity_count))
    print("Relationship facts: {:,}".format(relationship_count))
    print(
        "Unmatched relationship endpoints: {:,} source, {:,} target".format(
            unmatched_source_nodes, unmatched_target_nodes
        )
    )
    if average_score is not None:
        print("Average entity DQ score: {:.2f}".format(average_score))


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Build a SQLite star schema from cleaned entity, node, and relationship CSVs."
        )
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=DEFAULT_INPUT_DIR,
        help="Directory containing cleaned CSV files (default: data/processed)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="SQLite database output path (default: data/processed/panama_star_schema.db)",
    )
    args = parser.parse_args()

    try:
        build_star_schema(args.input_dir, args.output)
    except (OSError, csv.Error, sqlite3.Error, ValueError, RuntimeError) as error:
        print("Error: {}".format(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
