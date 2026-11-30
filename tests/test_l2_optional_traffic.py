from datetime import datetime

import duckdb
import pyarrow as pa
import pytest

from src.clean.l2_optional_traffic import clean_s9, clean_s10, clean_s11


def con_with(rows, fetches=True):
    con = duckdb.connect()
    con.register('l1', pa.Table.from_pylist(rows))
    if fetches:
        files = {(r['bundle'], r['index']) for r in rows}
        con.register('fetches', pa.Table.from_pylist([
            {'bundle': b, 'index': i, 'fetch_time': datetime(2025, 8, 5, 0, 7)} for b, i in files]))
    return con


def lane(**kw):
    row = dict(bundle='20250801.zip', index=1, date='2025-08-04', period_from='00:00:00',
        period_to='00:00:30', detector_id='AID20011', direction='East', lane_position=0,
        lane_id='Fast Lane', speed='70', volume='0', occupancy='0', sd='0', valid='Y')
    return row | kw


def test_s9_distinguishes_duplicate_conflict_and_true_zero():
    rows = [lane(), lane(lane_position=1),
            lane(lane_id='Slow Lane', speed='20', volume='3', lane_position=2),
            lane(lane_id='Slow Lane', speed='21', volume='3', lane_position=3),
            lane(detector_id='AID20012', speed='0', volume='0', valid='N')]
    con = con_with(rows)
    clean_s9(con)
    assert con.sql('SELECT count(*) FROM l2').fetchone()[0] == 2
    assert con.sql('SELECT count(*) FROM duplicates').fetchone()[0] == 1
    assert con.sql('SELECT count(*) FROM quarantine').fetchone()[0] == 2
    assert con.sql('SELECT min(time),bool_and(midnight_corrected) FROM l2').fetchone() == (datetime(2025,8,5),True)
    # A zero is an observation/placeholder, not a null; an offline S9 row is kept flagged.
    assert con.sql("SELECT speed,valid FROM l2 WHERE detector_id='AID20012'").fetchone() == (0.0,False)


def test_s9_does_not_renumber_by_unstable_file_order():
    con = con_with([lane(lane_id='Slow Lane',lane_position=0),lane(lane_id='Fast Lane',lane_position=1)])
    clean_s9(con)
    assert con.sql('SELECT lane_id,lane_position FROM l2 ORDER BY lane_position').fetchall() == [('Slow Lane',0),('Fast Lane',1)]


def test_s9_does_not_double_correct_already_correct_midnight():
    con = con_with([lane(date='2025-08-05')]);clean_s9(con)
    assert con.sql('SELECT time,midnight_corrected FROM l2').fetchone()==(datetime(2025,8,5),False)


def test_s9_remaining_lane_explicitly_marked_partial_after_conflict():
    con=con_with([lane(speed='40',volume='3'),lane(speed='41',volume='4',lane_position=1),
                  lane(lane_id='Slow Lane',lane_position=2)])
    clean_s9(con)
    assert con.sql('SELECT n_observed_lanes,partial_after_conflict_quarantine,l2_rule FROM l2').fetchone()==(1,True,'S9_MIDNIGHT_DATE,S9_BLOCK_PARTIAL_AFTER_CONFLICT')


@pytest.mark.parametrize('change',[{'occupancy':'-1'},{'volume':'0.5'},{'valid':'X'},{'period_to':'00:01:00'},{'speed':'nan'}])
def test_s9_unknown_bad_cases_fail(change):
    con=con_with([lane(**change)])
    with pytest.raises(ValueError):clean_s9(con)


def segment(**kw):
    return dict(bundle='20250801.zip',index=1,date='2025-08-05',time='00:03:00',irn_version='20221210',
                segment_id='100',speed='50',valid='Y') | kw


def test_s11_offline_quarantined_online_suspects_retained():
    con=con_with([segment(),segment(segment_id='101',speed='121.0'),segment(segment_id='102',valid='N'),
                  segment(segment_id='103',speed='0.0')]);clean_s11(con)
    assert con.sql('SELECT count(*) FROM l2').fetchone()[0]==3
    assert con.sql('SELECT count(*) FROM quarantine').fetchone()[0]==1
    assert con.sql("SELECT integer_speed_suspect FROM l2 WHERE segment_id='100'").fetchone()[0]
    assert con.sql("SELECT possible_cap_121 FROM l2 WHERE segment_id='101'").fetchone()[0]
    assert con.sql("SELECT speed FROM l2 WHERE segment_id='103'").fetchone()[0]==0


def test_s11_does_not_assume_regular_two_minute_grid():
    con=con_with([segment(time='00:04:00')]);clean_s11(con)
    assert con.sql('SELECT off_odd_minute_grid FROM l2').fetchone()[0]


def test_s11_unknown_valid_and_duplicate_fail():
    con=con_with([segment(valid='X')])
    with pytest.raises(ValueError,match='unknown valid'):clean_s11(con)
    con=con_with([segment(),segment()])
    with pytest.raises(ValueError,match='duplicate observation'):clean_s11(con)


def test_s10_keeps_conflicting_direction_with_version():
    row=dict(file='old.csv',row=1,AID_ID_Number='AID20051',District='Wan Chai',
        Road_EN='Harbour Road - Westbound',Road_TC='港灣道',Road_SC='港湾道',
        Easting='835000',Northing='815000',Latitude='22.3',Longitude='114.1',Direction='East',Rotation='90')
    con=con_with([row],False);clean_s10(con,'20231201')
    assert con.sql('SELECT version,Direction,direction_in_name,direction_name_conflict FROM l2').fetchone()==('20231201','East','West',True)
    for change in [{'Rotation':'360'},{'Rotation':'45.5'},{'Direction':'Eastish'}]:
        con=con_with([row|change],False)
        with pytest.raises(ValueError,match='unexpected coordinates/direction'):clean_s10(con,'20231201')
