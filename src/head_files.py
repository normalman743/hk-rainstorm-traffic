"""Print the first five rows of each Parquet, CSV or TSV file.

    python -m src.head_files data/interim/l1/s1
    python -m src.head_files data/interim/l1/s1/202405.parquet

Accepts one or more files or folders. Folder contents are processed in name
order, without entering subfolders. Prints all columns without truncating
cell contents. Reads only a preview; does not modify files.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import duckdb


SUFFIXES = {".parquet", ".csv", ".tsv"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="+", type=Path, help="files or folders (not recursive)")
    args = parser.parse_args()
    failed = False
    with duckdb.connect() as con:
        for path in args.paths:
            if path.is_dir():
                files = sorted(p for p in path.iterdir()
                               if p.is_file() and p.suffix.lower() in SUFFIXES)
                if not files:
                    print(f"No Parquet/CSV/TSV files in {path}", file=sys.stderr, flush=True)
                    failed = True
                    continue
            elif path.is_file() and path.suffix.lower() in SUFFIXES:
                files = [path]
            else:
                print(f"Missing file or unsupported format: {path}", file=sys.stderr, flush=True)
                failed = True
                continue
            for file in files:
                print(f"\n=== {file} ===", flush=True)
                try:
                    if file.suffix.lower() == ".parquet":
                        data = con.read_parquet(str(file))
                    else:
                        data = con.read_csv(str(file), header=True, all_varchar=True,
                                            delimiter="\t" if file.suffix.lower() == ".tsv" else ",")
                    head = data.limit(5).fetchdf()
                    print(head.to_string(index=False, max_cols=None, max_colwidth=None), flush=True)
                except Exception as exc:
                    print(f"Could not preview {file}: {exc}", file=sys.stderr, flush=True)
                    failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
