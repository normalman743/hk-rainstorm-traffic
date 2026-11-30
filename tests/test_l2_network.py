"""Regression checks for source-version identity, sparse missingness and ISO WKB."""
import csv
import struct

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from src.clean import l2_network as network


def point(x=800000, y=820000):
    return struct.pack('<BI2d', 1, 1, x, y)


def test_wkb_preserves_measures_and_curves_and_rejects_corruption():
    # A measured MultiCurve containing a measured circular string.
    circular = struct.pack('<BII9d', 1, 2008, 3, 800000, 820000, 0,
                           800001, 820001, 1, 800002, 820000, 2)
    curve = struct.pack('<BII', 1, 2011, 1)+circular
    assert network.wkb_structure(curve) == (2011, (800000, 820000, 800002, 820001))
    with pytest.raises(ValueError, match='truncated'):
        network.wkb_structure(curve[:-1])
    with pytest.raises(ValueError, match='trailing'):
        network.wkb_structure(point()+b'x')
    with pytest.raises(ValueError, match='nonfinite'):
        network.wkb_structure(point(float('nan')))


def test_s14_header_order_mapping_and_version_keys(tmp_path, monkeypatch):
    l1, l2 = tmp_path/'l1', tmp_path/'l2'
    folder = l1/'s14'; folder.mkdir(parents=True)
    monkeypatch.setattr(network, 'L1_DIR', l1)
    monkeypatch.setattr(network, 'L2_DIR', l2)
    for stamp, values in [('20210801', {'Road Name': [' Route 8 '], 'Segment ID': [' 42 ']}),
                          ('20230901', {'irn_id': ['42'], 'ucase(route)': ['8']})]:
        pq.write_table(pa.table({'file': ['source.csv'], 'row': [1], **values}),folder/(stamp+'.parquet'))
    c=duckdb.connect()
    counts=network.build_s14(c)
    assert [r['changed_attribute_cells'] for r in counts]==[2,0]
    old=c.execute('select segment_id,route,raw_route from read_parquet(?)',[str(l2/'s14/20210801.parquet')]).fetchone()
    assert old==(42,'Route 8',' Route 8 ')
    newer=c.execute('select route from read_parquet(?)',[str(l2/'s14/20230901.parquet')]).fetchone()
    assert newer==('8',)


def test_s14_conflicting_keys_fail_instead_of_arbitrarily_deduplicating(tmp_path,monkeypatch):
    p=tmp_path/'l1/s14';p.mkdir(parents=True)
    monkeypatch.setattr(network,'L1_DIR',tmp_path/'l1')
    pq.write_table(pa.table({'file':['x','x'],'row':[1,2],'irn_id':['4','4'],'route':['A','B']}),p/'20230901.parquet')
    with pytest.raises(ValueError,match='segment keys'):
        network.build_s14(duckdb.connect())


def test_network_missing_empty_and_absent_fields_remain_distinguishable(tmp_path,monkeypatch):
    l1,l2=tmp_path/'l1',tmp_path/'l2'
    p=l1/'s12/CENTERLINE';p.mkdir(parents=True)
    monkeypatch.setattr(network,'L1_DIR',l1)
    monkeypatch.setattr(network,'L2_DIR',l2)
    manifest=tmp_path/'layers.csv';monkeypatch.setattr(network,'MANIFEST',manifest)
    with manifest.open('w',newline='')as f:
        w=csv.DictWriter(f,fieldnames=['bundle','index','layer','member','crs','n_features'])
        w.writeheader()
        for month,version in [('202405','20240528-1049'),('202507','20250725-1050')]:
            w.writerow(dict(bundle=month+'01.zip',index=0,layer='CENTERLINE',
                            member=version+'-RdNet_IRNP.gdb.zip',crs='EPSG:2326',n_features=2))
    for month in ['202405','202507']:
        data={'bundle':[month+'01.zip']*2,'index':[0,0],'OBJECTID':[1,2],
              'STREET_ENAME':[' Foo ',None],'REMARKS':['',None],
              'ROUTE_ID':[41,42],'SHAPE':[point(),point(800100)]}
        if month=='202507':data['NEW_FIELD']=['later',None]
        pq.write_table(pa.table(data),p/(month+'.parquet'))
    c=duckdb.connect()
    counts,schema,geo=network.build_s12(c)
    assert sum(r['input_rows']for r in counts)==4
    assert all(r['excluded_rows']==0 for r in counts)
    assert sum(r['n']for r in geo)==4
    assert not any(r['attribute']=='NEW_FIELD'and r['version'].startswith('202405')for r in schema)
    attrs=l2/'s12/attributes/CENTERLINE/202405.parquet'
    values=c.execute('select attribute,raw_value,value,value_state from read_parquet(?) where source_object_id=1 order by attribute',[str(attrs)]).fetchall()
    assert ('STREET_ENAME',' Foo ','Foo','present')in values
    assert ('REMARKS','','','source_empty_string')in values
    # NULLs are absent cells in attributes, not silently filled with 0/empty string.
    assert c.execute("select count(*) from read_parquet(?) where source_object_id=2 and attribute in ('STREET_ENAME','REMARKS')",[str(attrs)]).fetchone()[0]==0
    assert c.execute('select geometry_wkb from read_parquet(?) where source_object_id=1',[str(l2/'s12/core/CENTERLINE/202405.parquet')]).fetchone()[0]==point()
