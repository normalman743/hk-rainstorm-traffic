"""Text profile of a folder of parquet files.

    .venv/bin/python -m src.profile_columns \\
        data/interim/l1/s1 data/interim/checks/profiles/l1_s1_profile.csv \\
        data/interim/l2/s1 data/interim/checks/profiles/l2_s1_profile.csv

Arguments come in pairs: an input folder, then the output CSV. Repeat for
another folder. Every parquet file in a folder is read together. Subfolders
are not entered. The files in one folder must share column names and types.
A file that lacks a column raises, and the message names that file and the
missing columns.

Values retain their stored types during profiling. Each column reports how
many distinct non-NULL values, nulls and empty strings it has, plus up to five
distinct non-NULL examples from the first 2,000 rows. NULLs are counted
separately and excluded from the distinct count and examples. The empty
string is a value. Example values are converted to text for the output CSV.
Numeric columns also report their minimum and maximum, ignoring NULLs.
These are calculated in the same query as the counts. Other types leave
these fields blank, as do numeric columns with no non-NULL values.
"""

from __future__ import annotations

import argparse
import csv
import json
import time

import duckdb

from pathlib import Path

from src.config import ROOT

SAMPLE = 5
NUMERIC_TYPES = {"TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "BIGNUM",
                 "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT", "UHUGEINT",
                 "FLOAT", "DOUBLE"}
FIELDS = ["dataset", "rows", "columns", "name", "data_type", "n_distinct", "n_null", "n_null_pct",
          "n_empty", "n_empty_pct", "min", "max",
          *[f"example_{i}" for i in range(1, SAMPLE + 1)]]


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _show(value):
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray)):
        return value[:8].hex()
    return str(value)


def _pct(count, rows) -> str:
    if not rows:
        return ""
    return f"{100 * count / rows:.6f}"


def _cell(value: str | None) -> str:
    if value is None:
        return ""
    return json.dumps(value, ensure_ascii=False)


def _file_label(path, paths) -> str:
    name = path.name
    if sum(p.name == name for p in paths) > 1:
        return str(path)
    return name


def columns_of(con: duckdb.DuckDBPyConnection, path) -> list[tuple[str, str]]:
    schema = con.execute("DESCRIBE SELECT * FROM read_parquet(?)", [str(path)]).fetchall()
    return [(name, typ) for name, typ, *_ in schema]


def require_same_columns(con: duckdb.DuckDBPyConnection, paths) -> None:
    """Raise when the files do not share one column list. The message names each file
    and the columns it does not have."""
    found = [(path, dict(columns_of(con, path))) for path in paths]
    all_names = set().union(*(mapping for _, mapping in found))
    problems = []
    for path, mapping in found:
        missing = sorted(all_names - mapping.keys())
        if missing:
            problems.append(f"{_file_label(path, paths)} has no {', '.join(missing)}")
    for name in sorted(all_names):
        kinds: dict[str, list[str]] = {}
        for path, mapping in found:
            if name in mapping:
                kinds.setdefault(mapping[name], []).append(_file_label(path, paths))
        if len(kinds) > 1:
            detail = "; ".join(f"{typ} in {', '.join(files)}" for typ, files in sorted(kinds.items()))
            problems.append(f"{name} types differ: {detail}")
    if problems:
        raise ValueError("columns differ:\n" + "\n".join(problems))


def open_files(con: duckdb.DuckDBPyConnection, paths) -> None:
    """View `fields_data` over every file. Column lists are checked first."""
    if not paths or not all(path.is_file() for path in paths):
        raise FileNotFoundError(paths)
    require_same_columns(con, paths)
    con.read_parquet([str(path) for path in paths], union_by_name=True).create_view(
        "fields_data", replace=True)


def profile(con: duckdb.DuckDBPyConnection, view: str) -> list[dict]:
    """One row per column of `view`. `rows` and `columns` are the whole view."""
    started = time.perf_counter()
    schema = [(name, typ) for name, typ, *_ in con.execute(f"DESCRIBE {view}").fetchall()]
    print(f"  read schema: {time.perf_counter() - started:.2f}s", flush=True)
    pieces = ["count(*)"]
    for name, typ in schema:
        quoted = _q(name)
        pieces.append(f"count(*) FILTER (WHERE {quoted} IS NULL)")
        pieces.append(f"count(*) FILTER (WHERE {quoted} = '')" if typ == "VARCHAR" else "0")
        pieces.append(f"count(DISTINCT {quoted})")
        numeric = typ in NUMERIC_TYPES or typ.startswith("DECIMAL(")
        pieces.append(f"min({quoted})" if numeric else "NULL")
        pieces.append(f"max({quoted})" if numeric else "NULL")
    print("  full-data counts and numeric ranges (including COUNT DISTINCT)...", flush=True)
    started = time.perf_counter()
    stats = con.execute(f"SELECT {', '.join(pieces)} FROM {view}").fetchone()
    print(f"  full-data statistics: {time.perf_counter() - started:.2f}s", flush=True)
    rows, cursor = stats[0], 1
    started = time.perf_counter()
    sample = con.execute(f"SELECT * FROM {view} LIMIT 2000").fetchall()
    print(f"  read up to 2,000 example rows: {time.perf_counter() - started:.2f}s", flush=True)
    started = time.perf_counter()
    out = []
    for index, (name, typ) in enumerate(schema):
        n_null, n_empty, n_distinct, minimum, maximum = stats[cursor:cursor + 5]
        cursor += 5
        examples = []
        for record in sample:
            value = record[index]
            if value is None or value in examples:
                continue
            examples.append(value)
            if len(examples) == SAMPLE:
                break
        row = {"dataset": "", "rows": rows, "columns": len(schema), "name": name, "data_type": typ,
               "n_distinct": n_distinct, "n_null": n_null, "n_null_pct": _pct(n_null, rows),
               "n_empty": n_empty, "n_empty_pct": _pct(n_empty, rows),
               "min": minimum, "max": maximum}
        for i in range(SAMPLE):
            row[f"example_{i + 1}"] = _cell(_show(examples[i]) if i < len(examples) else None)
        out.append(row)
    print(f"  assemble column profiles: {time.perf_counter() - started:.2f}s", flush=True)
    return out


def parquet_files(folder: Path) -> list[Path]:
    """Parquet files directly in `folder`, in name order. Subfolders are not entered."""
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError(f"not a folder: {folder}")
    files = sorted(path for path in folder.iterdir() if path.is_file() and path.suffix == ".parquet")
    if not files:
        raise ValueError(f"no parquet files in {folder}")
    return files


def dataset_label(folder: Path) -> str:
    folder = folder.resolve()
    try:
        return str(folder.relative_to(ROOT))
    except ValueError:
        return str(folder)


def write(pairs: list[tuple[str, str]]) -> None:
    total_started = time.perf_counter()
    tmp = ROOT / ".tmp" / "profile_columns"
    tmp.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("SET threads=4")
    con.execute("SET memory_limit='2GB'")
    con.execute(f"SET temp_directory='{tmp}'")
    written = []
    for folder, dest in pairs:
        dataset_started = time.perf_counter()
        folder, out = Path(folder), Path(dest)
        print(f"profiling {dataset_label(folder)}", flush=True)
        started = time.perf_counter()
        paths = parquet_files(folder)
        open_files(con, paths)
        print(f"  find files and validate schemas ({len(paths)} files): "
              f"{time.perf_counter() - started:.2f}s", flush=True)
        name = dataset_label(folder)
        rows = profile(con, "fields_data")
        print(f"{name}: {rows[0]['rows']:,} rows, {rows[0]['columns']} columns" if rows else name,
              flush=True)
        started = time.perf_counter()
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_suffix(".csv.part")
        with part.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            writer.writeheader()
            for row in rows:
                row["dataset"] = name
                writer.writerow(row)
        part.replace(out)
        print(f"  write CSV: {time.perf_counter() - started:.2f}s", flush=True)
        print(f"  dataset total: {time.perf_counter() - dataset_started:.2f}s", flush=True)
        written.append(f"{out} ({len(rows)} columns)")
    con.close()
    print("wrote " + ", ".join(written), flush=True)
    print(f"total elapsed: {time.perf_counter() - total_started:.2f}s", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="+", help="input-folder output-file, repeatable")
    paths = parser.parse_args().paths
    if len(paths) % 2:
        parser.error("each input folder needs an output file")
    write(list(zip(paths[0::2], paths[1::2])))


if __name__ == "__main__":
    main()
