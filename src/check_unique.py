"""Check a composite key across files, without changing the source data.

    python -m src.check_unique data/interim/l1/s1 \
        --key detector_id lane_position date period_from --by detector_id

Accepts Parquet, CSV and TSV files or folders (not recursive). All selected
files are checked together, including duplicates across file boundaries.
CSV/TSV keys retain their text values. Matching is exact: no trimming,
type conversion or time correction is applied. NULL keys fail validation;
empty strings are reported as well and fail validation.
Exit status: 0 = unique and nonempty key; 1 = duplicate or missing key.
Optional --by checks one value of a key column at a time, reporting progress.
Intermediate tables are dropped after every batch so memory can be reused.
Each batch queries the input files again; this can be slower than one grouping.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import duckdb

from src.config import ROOT


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def check(paths: list[Path], keys: list[str], by: str | None = None) -> bool:
    if len(set(keys)) != len(keys):
        raise ValueError("key column names must not repeat")
    if by is not None and by not in keys:
        raise ValueError("--by must be one of the key columns")
    files = []
    for path in paths:
        candidates = sorted(path.iterdir()) if path.is_dir() else [path]
        selected = [p.resolve() for p in candidates
                    if p.is_file() and p.suffix.lower() in {".parquet", ".csv", ".tsv"}]
        if not selected:
            raise ValueError(f"no supported files: {path}")
        files.extend(selected)
    files = list(dict.fromkeys(files))
    tmp = ROOT / ".tmp" / "check_unique"
    tmp.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    key_sql = ", ".join(map(quote, keys))
    with duckdb.connect() as con:
        con.execute("SET threads=4")
        con.execute("SET memory_limit='2GB'")
        con.execute("SET temp_directory = ?", [str(tmp)])
        con.execute("SET preserve_insertion_order=false")
        views = []
        for i, file in enumerate(files):
            if file.suffix.lower() == ".parquet":
                relation = con.read_parquet(str(file))
            else:
                relation = con.read_csv(str(file), header=True, all_varchar=True,
                                         delimiter="\t" if file.suffix.lower() == ".tsv" else ",")
            missing = set(keys) - set(relation.columns)
            if missing:
                raise ValueError(f"{file}: missing key columns {sorted(missing)}")
            view = f"input_{i}"
            relation.project(key_sql).create_view(view)
            views.append(view)
        # Do not silently coerce keys of different stored types across files.
        schemas = [con.execute(f"DESCRIBE {view}").fetchall() for view in views]
        if any(schema != schemas[0] for schema in schemas[1:]):
            raise ValueError("key types differ across files; check their schemas first")
        con.execute("CREATE TEMP VIEW key_data AS " +
                    " UNION ALL ".join(f"SELECT * FROM {v}" for v in views))
        nulls = " OR ".join(f"{quote(k)} IS NULL" for k in keys)
        text_keys = [name for name, typ, *_ in schemas[0] if typ == "VARCHAR"]
        empty = " OR ".join(f"{quote(k)} = ''" for k in text_keys) or "FALSE"
        print(f"Checking {len(files)} files together; key: {', '.join(keys)}", flush=True)
        n, n_null, n_empty = con.execute(f"""SELECT count(*),
            count(*) FILTER (WHERE {nulls}), count(*) FILTER (WHERE {empty})
            FROM key_data""").fetchone()
        print(f"Rows: {n:,}; rows with NULL key: {n_null:,}; "
              f"rows with empty-string key: {n_empty:,}", flush=True)
        if by is None:
            batches = [None]
        else:
            print(f"Listing distinct {by} values...", flush=True)
            batches = [r[0] for r in con.execute(
                f"SELECT DISTINCT {quote(by)} FROM key_data ORDER BY 1 NULLS LAST").fetchall()]
        groups = involved = extra = 0
        for i, value in enumerate(batches, 1):
            batch_started = time.perf_counter()
            label = f"{by}={value!r}" if by else "all keys"
            print(f"[{i}/{len(batches)}] {label}: checking...", flush=True)
            where = f"WHERE {quote(by)} IS NOT DISTINCT FROM ?" if by else ""
            params = [value] if by else []
            try:
                con.execute(f"""CREATE TEMP TABLE duplicates AS
                    SELECT {key_sql}, count(*) AS occurrences
                    FROM key_data {where}
                    GROUP BY {key_sql} HAVING count(*) > 1""", params)
                g, rows, surplus = con.execute("""SELECT count(*),
                    coalesce(sum(occurrences), 0), coalesce(sum(occurrences - 1), 0)
                    FROM duplicates""").fetchone()
                groups += g
                involved += rows
                extra += surplus
                if g:
                    examples = con.execute(f"""SELECT * FROM duplicates
                        ORDER BY occurrences DESC, {key_sql} LIMIT 5""").fetchdf()
                    print(examples.to_string(index=False, max_cols=None, max_colwidth=None), flush=True)
                    del examples
            finally:
                con.execute("DROP TABLE IF EXISTS duplicates")
            elapsed = time.perf_counter() - started
            print(f"[{i}/{len(batches)}] {label}: duplicate groups={g:,}, "
                  f"rows involved={rows:,}, batch={time.perf_counter() - batch_started:.2f}s, "
                  f"elapsed={elapsed:.2f}s", flush=True)
        print(f"Duplicate key groups: {groups:,}; rows involved: {involved:,}; "
              f"extra rows beyond one per key: {extra:,}", flush=True)
        ok = groups == 0 and n_null == 0 and n_empty == 0
        print(f"{'PASS' if ok else 'FAIL'} ({time.perf_counter() - started:.2f}s)", flush=True)
        return ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="+", type=Path, help="files or folders (not recursive)")
    parser.add_argument("--key", nargs="+", required=True, help="columns forming the unique key")
    parser.add_argument("--by", help="check one value of this key column at a time")
    args = parser.parse_args()
    return 0 if check(args.paths, args.key, args.by) else 1


if __name__ == "__main__":
    raise SystemExit(main())
