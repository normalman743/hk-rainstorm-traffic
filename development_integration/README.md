# Development-month integration
Run from a fresh working directory containing the cleaned input at input/l3v2/data.duckdb. These scripts cover May 2024, July 2025 and August 2025. Use Python with duckdb, pandas, numpy, scipy, matplotlib and pyarrow installed.

    python integrate_s1.py --db input/l3v2/data.duckdb --out output
    python compare_intervals.py --out output
    python integrate_sources.py
    cp finish.py integration15/
    python integration15/finish.py
    python road/build.py integration15/integrated.duckdb

The first step builds 5- and 15-minute detector data. The second compares the two intervals. The remaining steps build the 15-minute cross-source database, checks and road-level outputs. On Windows, use Copy-Item in place of cp if needed. Use a fresh directory for each build.
