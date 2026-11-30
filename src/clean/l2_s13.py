"""S13 typed message versions and every archive observation, without inventing intervals.

Run .venv/bin/python -m src.clean.l2_s13. L1 and manifests remain unchanged.
No-message never means no incident. ANNOUNCEMENT_DATE and first_seen_at remain
separate; chronological anomalies are flagged, not silently repaired. Two known
DR Testing versions are quarantined, with their fetch observations preserved.
Optional empty text stays empty text (not numerical zero or an inferred location).
"""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
from datetime import datetime
from pathlib import Path
import re

import pyarrow as pa
import pyarrow.parquet as pq

from src.config import INTERIM_DIR
from src.clean.s13_parse import FIELDS

MONTHS = ('202405', '202507', '202508')
STATUSES = {'NEW', 'UPDATED', 'CLOSED'}
STATUS_CN = {'NEW': '最新情況', 'UPDATED': '更新情況', 'CLOSED': '完結'}
KNOWN_TESTS = {('118306', 'IN-25-04137'), ('116872', 'IN-25-03541')}
IDENTITY = ('bundle', 'index', 'position')


def observations(manifest: list[dict]) -> dict[tuple[str, int], list[dict]]:
    """Use every fetch, including byte-identical copies, through manifest group keys."""
    out = defaultdict(list)
    seen = set()
    for r in manifest:
        if not r['member'].endswith('-trafficnews.xml'):
            continue
        identity = (r['bundle'], int(r['index']))
        if identity in seen:
            raise ValueError(f'duplicate manifest identity: {identity}')
        seen.add(identity)
        bundle, index = r['group'].rsplit(':', 1)
        out[(bundle, int(index))].append({
            'fetch_bundle': r['bundle'], 'fetch_index': int(r['index']),
            'fetch_member': r['member'],
            'fetch_time': datetime.strptime(r['fetch_time'], '%Y%m%d-%H%M'),
        })
    for rs in out.values():
        rs.sort(key=lambda r: (r['fetch_time'], r['fetch_bundle'], r['fetch_index']))
    return dict(out)


def clean_rows(rows: list[dict], manifest: list[dict]):
    fetches = observations(manifest)
    ids = defaultdict(set)
    for r in rows:
        ids[r['ID'].strip()].add(r['INCIDENT_NUMBER'].strip())
    seen = set()
    accepted, quarantine, captures = [], [], []
    for raw in rows:
        key = tuple(raw[c] for c in IDENTITY)
        if key in seen:
            raise ValueError(f'duplicate L1 message identity: {key}')
        seen.add(key)
        if any(raw[c] is None for c in FIELDS):
            raise ValueError(f'{key}: absent XML element requires review, not automatic filling')
        r = dict(raw)
        flag = []
        for col in ('ID', 'INCIDENT_NUMBER', 'ANNOUNCEMENT_DATE', 'INCIDENT_STATUS_EN', 'INCIDENT_STATUS_CN'):
            trimmed = r[col].strip()
            if trimmed != r[col]:
                flag.append('S13_TRIM_CODES')
            r[col] = trimmed
        if not re.fullmatch(r'\d+', r['ID']):
            raise ValueError(f'{key}: ID is not numeric')
        if not re.fullmatch(r'IN-\d{2}-\d+', r['INCIDENT_NUMBER']):
            raise ValueError(f'{key}: incident number format changed')
        if r['INCIDENT_STATUS_EN'] not in STATUSES:
            raise ValueError(f'{key}: unknown status {r["INCIDENT_STATUS_EN"]}')
        if r['INCIDENT_STATUS_CN'] != STATUS_CN[r['INCIDENT_STATUS_EN']]:
            raise ValueError(f'{key}: conflicting English/Chinese status')
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}', r['ANNOUNCEMENT_DATE']):
            raise ValueError(f'{key}: announcement format changed')
        announced = datetime.strptime(r['ANNOUNCEMENT_DATE'], '%Y-%m-%dT%H:%M:%S')
        group = (r['bundle'], r['index'])
        if group not in fetches:
            raise ValueError(f'{key}: no archive capture in manifest')
        fs = fetches[group]
        first, last = fs[0]['fetch_time'], fs[-1]['fetch_time']
        test = any(re.search(r'\bDR\s+Testing\b', r[c], re.I) for c in ('CONTENT_EN', 'INCIDENT_DETAIL_EN', 'INCIDENT_HEADING_EN'))
        if test and (r['ID'], r['INCIDENT_NUMBER']) not in KNOWN_TESTS:
            raise ValueError(f'{key}: previously unknown test message, requires review')
        if test:
            flag.append('S13_TEST_MESSAGE')
        if first < announced:
            flag.append('S13_FETCH_BEFORE_ANNOUNCEMENT')
        if len(ids[r['ID']]) > 1:
            flag.append('S13_ID_REUSED')
        if any(r[c] != r[c].strip() for c in ('CONTENT_EN', 'CONTENT_CN')):
            flag.append('S13_CONTENT_WHITESPACE_PRESERVED')
        for col, bounds in [('LATITUDE', (-90, 90)), ('LONGITUDE', (-180, 180))]:
            if r[col].strip():
                # This source has no known coordinates in the study sample. Do not guess
                # the typing/CRS policy for a changed feed silently.
                value = float(r[col])
                if not bounds[0] <= value <= bounds[1]:
                    raise ValueError(f'{key}: invalid {col}')
                raise ValueError(f'{key}: new nonempty coordinate requires schema review')
        if not r['LATITUDE'].strip() and not r['LONGITUDE'].strip():
            flag.append('S13_COORDINATES_NOT_PROVIDED')
        r.update(message_id=int(r['ID']), incident_number=r['INCIDENT_NUMBER'],
                 announced_at=announced, first_seen_at=first, last_seen_at=last,
                 n_fetches=len(fs), analysis_eligible=not test,
                 location_text_available=bool(r['LOCATION_EN'].strip()),
                 district_text_available=bool(r['DISTRICT_EN'].strip()),
                 l2_rule=';'.join(sorted(set(flag))))
        (quarantine if test else accepted).append(r)
        for f in fs:
            captures.append({**{c: raw[c] for c in IDENTITY}, **f,
                             'message_id': r['message_id'], 'incident_number': r['incident_number'],
                             'status': r['INCIDENT_STATUS_EN'], 'analysis_eligible': not test})
    # Canonical rows are not enough to reconstruct status reversions; inspect captures.
    by_message = defaultdict(list)
    for f in captures:
        by_message[(f['message_id'], f['incident_number'])].append(f)
    reversions = set()
    for key, fs in by_message.items():
        closed_seen = False
        for f in sorted(fs, key=lambda x: (x['fetch_time'], x['fetch_bundle'], x['fetch_index'], x['position'])):
            if closed_seen and f['status'] in ('NEW', 'UPDATED'):
                reversions.add(key)
            closed_seen |= f['status'] == 'CLOSED'
    for r in accepted+quarantine:
        if (r['message_id'], r['incident_number']) in reversions:
            r['l2_rule'] += ';S13_STATUS_REAPPEARS_AFTER_CLOSED'
    return accepted, quarantine, captures


def write_parquet(path: Path, rows: list[dict], schema=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(rows, schema=schema)
    if any(table[c].null_count for c in table.column_names):
        raise ValueError(f'{path}: unexpected NULL in output')
    part = path.with_suffix('.parquet.part')
    pq.write_table(table, part, compression='zstd')
    part.replace(path)
    return table.schema


def build():
    rows = []
    for month in MONTHS:
        rows.extend(pq.read_table(INTERIM_DIR/'l1/s13'/f'{month}.parquet').to_pylist())
    with (INTERIM_DIR/'manifest/trafficnews.xml.csv').open() as f:
        manifest = list(csv.DictReader(f))
    accepted, quarantine, captures = clean_rows(rows, manifest)
    assert len(rows) == len(accepted)+len(quarantine)
    clean_schema = pa.Table.from_pylist(accepted).schema
    capture_schema = pa.Table.from_pylist(captures).schema
    checks = INTERIM_DIR/'checks'
    checks.mkdir(exist_ok=True)
    counts = []
    all_clean = accepted+quarantine
    for month in MONTHS:
        inside = lambda rs: [r for r in rs if r['bundle'].startswith(month)]
        a, q, original = inside(accepted), inside(quarantine), inside(rows)
        write_parquet(INTERIM_DIR/'l2/s13'/f'{month}.parquet', a, clean_schema)
        write_parquet(checks/f'l2_s13_quarantine_{month}.parquet', q, clean_schema)
        obs = [r for r in captures if r['fetch_bundle'].startswith(month)]
        write_parquet(INTERIM_DIR/'l2/s13_fetches'/f'{month}.parquet', obs, capture_schema)
        for name, n in [('input', len(original)), ('output', len(a)), ('quarantine', len(q)), ('fetch_observations', len(obs))]:
            counts.append((month, name, n))
        for flag, n in sorted(Counter(f for r in inside(all_clean) for f in set(r['l2_rule'].split(';')) if f).items()):
            counts.append((month, flag, n))
    # The warning comparison is by first observed time, not an inferred incident interval.
    import duckdb
    con = duckdb.connect()
    con.register('messages', pa.Table.from_pylist(all_clean, schema=clean_schema))
    warnings = INTERIM_DIR/'l2/s4/rainstorm.parquet'
    comparison = con.execute('''SELECT substr(bundle,1,6) AS study_month, analysis_eligible,
        count(*) AS n_rows, count(*) FILTER (WHERE EXISTS (
            SELECT 1 FROM read_parquet(?) w WHERE messages.first_seen_at>=w.start
            AND messages.first_seen_at<w."end")) first_seen_under_warning
        FROM messages GROUP BY 1,2 ORDER BY 1,2''', [str(warnings)]).fetchall()
    with (checks/'l2_s13_warning_check.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow(['month','analysis_eligible','rows','first_seen_under_warning']);w.writerows(comparison)
    with (checks/'l2_s13_counts.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow(['month','check','n']);w.writerows(counts)
    observed = sum(r['member'].endswith('-trafficnews.xml') for r in manifest)
    assert len(captures) == observed, 'study data currently have one message per snapshot'
    con.close()
    print(f'S13: {len(rows)} input = {len(accepted)} retained + {len(quarantine)} test versions quarantined; {len(captures)} fetch observations preserved')


if __name__ == '__main__':
    build()
