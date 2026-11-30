from datetime import datetime

import duckdb
import pandas as pd
import pytest

from src.clean.l2_s7 import issue_from_stats, validation_sql, warning_level


def validated(rows):
    con=duckdb.connect()
    columns=['bundle','index','updated','ending','latitude','longitude','rainfall']
    con.register('raw',pd.DataFrame(rows,columns=columns).assign(test_row=range(len(rows))))
    con.register('file_meta',pd.DataFrame([('x',1,datetime(2025,8,15,13),datetime(2025,8,15,13,15),0)],
        columns=['bundle','index','expected_updated','fetch_time','warning_at_issue']))
    con.execute('CREATE TABLE reference_grid(grid_cell_id INTEGER,lat DOUBLE,lon DOUBLE)')
    con.execute('INSERT INTO reference_grid VALUES(0,21.600,115.097),(1,22.825,114.166)')
    return con.execute(validation_sql()+' ORDER BY test_row').df()


def test_equivalent_coordinate_is_not_missing_or_corrupt():
    out=validated([('x',1,'202508151300','202508151330','21.60','115.097','0.00')])
    assert out.reject_reason.tolist()==['']
    assert out.coordinate_noncanonical.tolist()==[True]
    assert out.lat.tolist()==[21.6]


def test_coordinate_is_never_rounded_to_repair_a_corrupt_grid_cell():
    out=validated([('x',1,'202508151300','202508151330','22.825','114.1663','0.02')])
    assert out.reject_reason.tolist()==['not_reference_grid_cell']


def test_bad_issue_end_and_coordinate_are_quarantined_separately():
    out=validated([
        ('x',1,'2025081151300','202508151330','21.600','115.097','0.00'),
        ('x',1,'202508151300','202508151340','21.600','115.097','0.00'),
        ('x',1,'202508151300','202508151330','22..825','115.097','0.00'),
        ('x',1,'202508151312','202508151342','21.600','115.097','0.00'),
    ])
    assert 'invalid_issue_time' in out.reject_reason.iloc[0]
    assert out.reject_reason.iloc[1]=='invalid_forecast_end'
    assert out.reject_reason.iloc[2]=='not_reference_grid_cell'
    assert out.reject_reason.iloc[3]=='invalid_issue_time'


def test_user_rain_limit_is_strict_and_raw_values_are_not_capped():
    out=validated([
        ('x',1,'202508151300','202508151330','21.600','115.097','5406.92'),
        ('x',1,'202508151300','202508151330','21.600','115.097','-1.00'),
        ('x',1,'202508151300','202508151330','21.600','115.097','NaN'),
        ('x',1,'202508151300','202508151330','21.600','115.097','158.00'),
        ('x',1,'202508151300','202508151330','21.600','115.097','158.01'),
    ])
    assert out.rain_mm.iloc[0]==5406.92
    assert out.reject_reason.iloc[0]=='rainfall_above_project_limit'
    assert out.reject_reason.iloc[1]=='invalid_rainfall'
    assert out.reject_reason.iloc[2]=='invalid_rainfall'
    assert out.reject_reason.iloc[3]==''
    assert out.reject_reason.iloc[4]=='rainfall_above_project_limit'


def test_issue_metadata_cannot_ambiguously_choose_valid_times():
    assert issue_from_stats('2025072230512;202507230512;20257230512')==datetime(2025,7,23,5,12)
    with pytest.raises(ValueError,match='unambiguous'):
        issue_from_stats('202508151300;202508151312')


def test_warning_interval_is_half_open():
    start,end=datetime(2025,8,5,5,50),datetime(2025,8,5,17,5)
    warnings=[(start,end,3)]
    assert warning_level(start,warnings)==3
    assert warning_level(end,warnings)==0
