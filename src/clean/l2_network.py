"""Version-preserving S12/S14 L2, with explicit missingness and byte-identical geometry.

Run: .venv/bin/python -m src.clean.l2_network

S12 core/<LAYER>/<YYYYMM>.parquet stores every feature's source key, version and
original ISO WKB. attributes/<LAYER>/<YYYYMM>.parquet stores every non-NULL
attribute as raw_value/value, source/clean types, original field name, value_state
and rule. An absent attribute row means source NULL, not zero or inapplicable;
the schema audit distinguishes source NULL from a field absent in that version.
Thus output cells contain no NULL without inventing values. Reconstruct raw
attributes using raw_value cast to raw_type and the schema audit; empty strings
have an explicit row. This is a storage representation, not resolved missingness.

S14/<version>.parquet normalizes the three published headers by name, retaining
all six versions, source field names and original ID/route strings. No cross-source
join, future geometry backfill, resampling, imputation or feature selection occurs.
"""
from __future__ import annotations

import csv
from collections import Counter
from datetime import datetime
import math
from pathlib import Path
import re
import struct
import tempfile

import duckdb
import pyarrow.parquet as pq

from src.clean.s1_parse import L1_DIR
from src.clean.l2_s1 import L2_DIR, CHECKS_DIR

MANIFEST = CHECKS_DIR / 's12_layers.csv'
S14_HEADERS = {
    frozenset({'Road Name', 'Segment ID'}): ('Segment ID', 'Road Name'),
    frozenset({'route', 'irn_id'}): ('irn_id', 'route'),
    frozenset({'irn_id', 'ucase(route)'}): ('irn_id', 'ucase(route)'),
}
FREE_TEXT = re.compile(r'REMARK|DESCRIPTION|ADDRESS', re.I)
BUSINESS_KEYS = {
    'CENTERLINE':'ROUTE_ID', 'INTERSECTION':'INT_ID', 'TURN':'TURN_ID',
    'BUS_ONLY_LANE':'BUS_ONLY_LANE_ID', 'NSR':'NSR_ID', 'ONSTREETPARK':'FEATUREID',
    'GISP_ON_STREET_PARKING':'FEATUREID', 'PEDESTRIAN_ZONE':'PED_ZONE_ID',
    'PERMIT':'PERMIT_ID', 'PROHIBITION':'PROHIBITION_ID', 'ROUNDABOUT':'R_ABOUT_ID',
    'RUN_IN_OUT':'RUN_IN_OUT_ID', 'SPEED_LIMIT':'SPEED_LIMIT_ID',
    'TRAFFIC_FEATURES':'FEATURE_ID', 'VEHICLE_RESTRICTION':'VR_ID',
}


def qi(name):
    return '"'+name.replace('"', '""')+'"'


def literal(value):
    return "'"+str(value).replace("'", "''")+"'"


def wkb_structure(data):
    """Parse ISO WKB Points/lines/polygons/curves recursively without rewriting it.

    Returns root type and XY bounds. Verifies complete consumption, finite
    coordinates and nested dimensionality. This is a structural check, NOT GEOS
    topological validity or a claim that geometry is physically correct.
    """
    offset = 0
    coords = []

    def geometry():
        nonlocal offset
        if offset+5 > len(data):
            raise ValueError('truncated WKB header')
        endian = data[offset]
        if endian not in (0, 1):
            raise ValueError('invalid WKB endian')
        fmt = '<' if endian else '>'
        kind = struct.unpack_from(fmt+'I', data, offset+1)[0]
        offset += 5
        dim_code, base = divmod(kind, 1000)
        if dim_code not in (0, 1, 2, 3):
            raise ValueError('not ISO WKB dimensionality')
        dims = 2+(dim_code in (1, 3))+(dim_code in (2, 3))

        def uint():
            nonlocal offset
            if offset+4 > len(data):
                raise ValueError('truncated WKB count')
            n = struct.unpack_from(fmt+'I', data, offset)[0]
            offset += 4
            return n

        def points(n):
            nonlocal offset
            if offset+8*dims*n > len(data):
                raise ValueError('truncated WKB coordinates')
            for _ in range(n):
                p = struct.unpack_from(fmt+'d'*dims, data, offset)
                if not all(math.isfinite(v) for v in p):
                    raise ValueError('nonfinite WKB coordinate')
                coords.append(p[:2])
                offset += 8*dims

        if base == 1:
            points(1)
        elif base in (2, 8):
            n = uint()
            if n < 2 or base == 8 and (n < 3 or n % 2 == 0):
                raise ValueError('empty/invalid line vertex count')
            points(n)
        elif base == 3:
            for _ in range(uint()):
                points(uint())
        elif base in (4, 5, 6, 7, 9, 10, 11, 12):
            n = uint()
            if n == 0:
                raise ValueError('empty WKB collection')
            for _ in range(n):
                child, child_dim = geometry()
                allowed = {4: {1}, 5: {2}, 6: {3}, 9: {2, 8}, 10: {2, 8, 9},
                           11: {2, 8, 9}, 12: {3, 10}}
                if base in allowed and child not in allowed[base]:
                    raise ValueError('invalid child geometry type')
                if child_dim != dim_code:
                    raise ValueError('mixed nested WKB dimensions')
        else:
            raise ValueError(f'unsupported ISO WKB type {kind}')
        return base, dim_code

    base, dim = geometry()
    if offset != len(data) or not coords:
        raise ValueError('WKB trailing bytes or no coordinates')
    return dim*1000+base, (min(p[0] for p in coords), min(p[1] for p in coords),
                           max(p[0] for p in coords), max(p[1] for p in coords))


def normalized(name, typ):
    q = qi(name)
    if name == 'LAST_UPDATED_DATE' and typ == 'VARCHAR':
        return f"strptime(trim({q}), '%d/%m/%Y')", 'TIMESTAMP', 'N2_date_format'
    if name in ('X_COOR', 'Y_COOR'):
        return f'cast({q} as DOUBLE)', 'DOUBLE', 'N3_type_harmonized'
    if re.fullmatch(r'RD_ID_[789]', name) and typ == 'DOUBLE':
        return f'cast({q} as INTEGER)', 'INTEGER', 'N3_type_harmonized'
    if typ == 'VARCHAR' and not FREE_TEXT.search(name):
        return f'trim({q})', typ, 'N1_trim'
    return q, typ, ''


def write(con, query, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix('.parquet.part')
    con.execute(f'COPY ({query}) TO {literal(part)} (FORMAT PARQUET, COMPRESSION ZSTD)')
    part.replace(path)


def write_csv(path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def build_s14(con):
    counts = []
    for f in sorted((L1_DIR/'s14').glob('*.parquet')):
        con.read_parquet(str(f)).create_view('raw', replace=True)
        cols = [r[0] for r in con.sql('describe raw').fetchall()]
        business = frozenset(set(cols)-{'file', 'row'})
        if business not in S14_HEADERS:
            raise ValueError(f'S14 unknown header {cols}')
        id_col, route_col = S14_HEADERS[business]
        sid, route = qi(id_col), qi(route_col)
        bad = con.sql(f"select count(*) from raw where {sid} is null or not regexp_full_match(trim({sid}), '[0-9]+') or {route} is null or trim({route})='' or file is null or row is null").fetchone()[0]
        if bad:
            raise ValueError(f'S14 {f.stem}: invalid required values {bad}')
        count, unique = con.sql(f'select count(*),count(distinct cast(trim({sid}) as BIGINT)) from raw').fetchone()
        if count != unique:
            raise ValueError(f'S14 {f.stem}: conflicting/repeated segment keys')
        changed = con.sql(f'select count(*) filter(where {sid}<>trim({sid})) + count(*) filter(where {route}<>trim({route})) from raw').fetchone()[0]
        query = f'''select {literal(f.stem)} as version, file as source_file, row as source_row,
          {literal(id_col)} as raw_id_field, {literal(route_col)} as raw_route_field,
          {sid} as raw_segment_id, {route} as raw_route,
          cast(trim({sid}) as BIGINT) as segment_id, trim({route}) as route,
          case when {sid}<>trim({sid}) or {route}<>trim({route}) then 'N1_trim;N4_header_mapping'
          else 'N4_header_mapping' end as l2_rule from raw'''
        dest = L2_DIR/'s14'/f.name
        write(con, query, dest)
        result = con.execute('select * from read_parquet(?)', [str(dest)]).fetchall()
        if len(result) != count or any(v is None for row in result for v in row):
            raise ValueError('S14 output count/NULL mismatch')
        counts.append(dict(source='S14', layer='routes', version=f.stem, input_rows=count,
                           output_rows=count, excluded_rows=0, changed_attribute_cells=changed,
                           attributes_present=0, source_null_cells=0, geometry_rows=0,
                           geometry_checked=0))
    return counts


def build_s12(con):
    with MANIFEST.open(newline='') as f:
        manifest = list(csv.DictReader(f))
    versions = {(r['bundle'], int(r['index']), r['layer']): r for r in manifest}
    schema_rows, count_rows, geometry_rows = [], [], []
    for folder in sorted((L1_DIR/'s12').iterdir()):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob('*.parquet')):
            layer = folder.name
            con.read_parquet(str(path)).create_view('raw', replace=True)
            schema = con.sql('describe raw').fetchall()
            columns = {r[0]: r[1] for r in schema}
            object_col = 'OBJECTID' if 'OBJECTID' in columns else 'FEATUREID'
            geom = next((n for n,t in columns.items() if t == 'BLOB'), None)
            key = f'bundle, "index", {qi(object_col)}'
            count, unique = con.sql(f'select count(*), count(distinct ({key})) from raw').fetchone()
            if count != unique:
                raise ValueError(f'S12 {layer}/{path.name}: repeated source key')
            if layer in BUSINESS_KEYS:
                business=qi(BUSINESS_KEYS[layer])
                duplicate,missing=con.sql(f'''select count(*)-count(distinct(bundle,"index",{business})),
                    count(*) filter(where {business} is null) from raw''').fetchone()
                if duplicate or missing:
                    raise ValueError(f'S12 {layer}: missing/repeated versioned business key')
            for n in ('bundle', 'index', object_col, *([geom] if geom else [])):
                if con.sql(f'select count(*) from raw where {qi(n)} is null').fetchone()[0]:
                    raise ValueError(f'S12 missing core {layer}.{n}')
            vrows=[]
            for bundle,index,n in con.sql('select bundle,"index",count(*) from raw group by all').fetchall():
                m = versions[(bundle,index,layer)]
                if n != int(m['n_features']):
                    raise ValueError('S12 manifest row count mismatch')
                version = m['member'].split('-RdNet')[0]
                datetime.strptime(version, '%Y%m%d-%H%M')
                if m['crs'] not in ('EPSG:2326', ''):
                    raise ValueError('S12 unexpected CRS')
                vrows.append((bundle,index,version))
            con.execute('create or replace temp table v(bundle VARCHAR, source_index INTEGER, version VARCHAR)')
            con.executemany('insert into v values (?,?,?)',vrows)
            core_query = f'''select raw.bundle, raw."index" as source_index,
                cast(raw.{qi(object_col)} as BIGINT) as source_object_id,
                v.version, {literal(object_col)} as source_id_field,
                {literal(layer)} as layer, {literal(str(path.relative_to(L1_DIR)))} as source_file'''
            if geom:
                core_query += f', {qi(geom)} as geometry_wkb, {literal(geom)} as source_geometry_field'
            core_query += ', \'N0_version_preserved\' as l2_rule from raw join v on raw.bundle=v.bundle and raw."index"=v.source_index'
            core_dest = L2_DIR/'s12/core'/layer/path.name
            write(con,core_query,core_dest)
            facts=[]
            for name,typ,*_ in schema:
                if name in ('bundle','index',object_col,geom):
                    continue
                q = qi(name)
                expr,clean_type,rule = normalized(name,typ)
                if clean_type == 'INTEGER' and typ == 'DOUBLE':
                    if con.sql(f'select count(*) from raw where {q} is not null and (not isfinite({q}) or {q}<>trunc({q}))').fetchone()[0]:
                        raise ValueError(f'S12 nonintegral ID {name}')
                rawstr,cleanstr=f'cast({q} as VARCHAR)',f'cast({expr} as VARCHAR)'
                nonfinite = f'({q} is not null and not isfinite({q}))' if typ in ('DOUBLE','FLOAT','REAL') else 'false'
                sentinel = f'trim({rawstr}) in (\'-99\',\'-99.0\')'
                # CAST is strict; invalid timestamp/type formats fail before publication.
                facts.append(f'''select bundle, "index" as source_index,
                  cast({qi(object_col)} as BIGINT) as source_object_id,
                  {literal(name)} as attribute, {literal(typ)} as raw_type,
                  {literal(clean_type)} as value_type, {rawstr} as raw_value,
                  {cleanstr} as value,
                  case when {rawstr}='' then 'source_empty_string'
                       when {cleanstr}='' then 'trimmed_to_empty_string'
                       else 'present' end as value_state,
                  case when {nonfinite} then 'nonfinite_unresolved'
                       when {sentinel} then 'sentinel_candidate_unresolved'
                       else '' end as quality_flag,
                  case when {rawstr} is distinct from {cleanstr} or {literal(typ)}<>{literal(clean_type)}
                       then {literal(rule)} else '' end as l2_rule
                  from raw where {q} is not null''')
                per_version=con.sql(f'''select bundle,"index",count(*) as n,
                  count(*) filter(where {q} is null) as nulls,
                  count(*) filter(where {rawstr}='') as empty,
                  count(*) filter(where {q} is not null and ({rawstr} is distinct from {cleanstr} or {literal(typ)}<>{literal(clean_type)})) as changed,
                  count(*) filter(where {nonfinite}) as nonfinite,
                  count(*) filter(where {sentinel}) as sentinel_candidates
                  from raw group by all''').fetchall()
                for b,i,n,missing,empty,changed,nonfinite_n,sentinel_n in per_version:
                    m=versions[(b,i,layer)]
                    schema_rows.append(dict(layer=layer,bundle=b,source_index=i,
                      version=m['member'].split('-RdNet')[0],attribute=name,
                      raw_type=typ,value_type=clean_type,rows=n,source_nulls=missing,
                      source_empty_strings=empty,changed_cells=changed,
                      nonfinite_values=nonfinite_n,sentinel_candidates=sentinel_n))
            attrs_dest=L2_DIR/'s12/attributes'/layer/path.name
            write(con,' union all '.join(facts),attrs_dest)
            con.read_parquet(str(core_dest)).create_view('core',replace=True)
            con.read_parquet(str(attrs_dest)).create_view('attrs',replace=True)
            if con.sql('select count(*) from core').fetchone()[0] != count:
                raise ValueError('S12 core conservation failed')
            for table in ('core','attrs'):
                cols=[r[0]for r in con.sql(f'describe {table}').fetchall()]
                null_cond=' or '.join(f'{qi(n)} is null' for n in cols)
                if con.sql(f'select count(*) from {table} where {null_cond}').fetchone()[0]:
                    raise ValueError(f'S12 NULL in {table}')
            if geom:
                mismatch=con.sql(f'''select count(*) from raw join core
                  on raw.bundle=core.bundle and raw."index"=core.source_index
                  and raw.{qi(object_col)}=core.source_object_id
                  where raw.{qi(geom)} is distinct from core.geometry_wkb''').fetchone()[0]
                if mismatch:
                    raise ValueError('S12 geometry bytes changed')
                geom_counts=Counter()
                for batch in pq.ParquetFile(core_dest).iter_batches(columns=['geometry_wkb'],batch_size=4096):
                    for data in batch.column(0).to_pylist():
                        kind,bounds=wkb_structure(data)
                        geom_counts[kind]+=1
                        # Only an EPSG:2326 broad sanity bound; not an HK border filter.
                        if not (0 < bounds[0] <= bounds[2] < 2e6 and 0 < bounds[1] <= bounds[3] < 2e6):
                            raise ValueError('S12 unreasonable EPSG:2326 XY bounds')
                geometry_rows.extend(dict(layer=layer,file=path.name,iso_type=k,n=n)for k,n in sorted(geom_counts.items()))
            # Every raw non-NULL cell must occur exactly once with original text/type.
            for name,typ,*_ in schema:
                if name in ('bundle','index',object_col,geom):
                    continue
                q=qi(name)
                loss=con.sql(f'''select count(*) from raw left join attrs
                  on raw.bundle=attrs.bundle and raw."index"=attrs.source_index
                  and raw.{qi(object_col)}=attrs.source_object_id and attrs.attribute={literal(name)}
                  where (raw.{q} is null and attrs.attribute is not null)
                     or (raw.{q} is not null and (attrs.attribute is null or attrs.raw_value is distinct from cast(raw.{q} as VARCHAR)))''').fetchone()[0]
                if loss:
                    raise ValueError(f'S12 raw attribute reconstruction failed {layer}.{name}: {loss}')
            rows_here=[r for r in schema_rows if r['layer']==layer and r['bundle'] in {b for b,i,v in vrows}]
            for b,i,v in vrows:
                rr=[r for r in rows_here if r['bundle']==b and r['source_index']==i]
                n=int(versions[(b,i,layer)]['n_features'])
                count_rows.append(dict(source='S12',layer=layer,version=v,input_rows=n,output_rows=n,
                   excluded_rows=0,changed_attribute_cells=sum(r['changed_cells'] for r in rr),
                   attributes_present=sum(r['rows']-r['source_nulls'] for r in rr),
                   source_null_cells=sum(r['source_nulls'] for r in rr),
                   geometry_rows=n if geom else 0,geometry_checked=n if geom else 0))
            print(f'S12 {layer}/{path.name}: {count:,} core rows; attributes and WKB verified',flush=True)
    expected={(r['layer'],r['member'].split('-RdNet')[0]) for r in manifest}
    observed={(r['layer'],r['version'])for r in count_rows}
    if expected != observed or len(count_rows)!=len(expected):
        raise ValueError(f'S12 layer/version coverage mismatch: missing {expected-observed}, extra {observed-expected}')
    return count_rows,schema_rows,geometry_rows


def build():
    con=duckdb.connect()
    con.execute('set threads=2')
    con.execute("set memory_limit='1GB'")
    # Concurrent source cleaners must not share DuckDB's default .tmp files.
    with tempfile.TemporaryDirectory(prefix='hk-network-duckdb-') as temp:
        con.execute(f'SET temp_directory={literal(temp)}')
        counts=build_s14(con)
        network,schema,geometry=build_s12(con)
        con.close()
    counts.extend(network)
    write_csv(CHECKS_DIR/'l2_network_counts.csv',counts,list(counts[0]))
    write_csv(CHECKS_DIR/'l2_network_schema.csv',schema,list(schema[0]))
    write_csv(CHECKS_DIR/'l2_network_geometry.csv',geometry,list(geometry[0]))
    print(f'Verified {sum(r["input_rows"] for r in counts):,} input features/records; no exclusions')


if __name__=='__main__':
    build()
