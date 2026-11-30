from copy import deepcopy

import pytest

from src.clean.l2_s13 import clean_rows
from src.clean.s13_parse import FIELDS


def message(index=0, status='NEW', **fields):
    r={c: '' for c in FIELDS}
    r.update(bundle='20250801.zip', index=index, position=0,
             ID='120000', INCIDENT_NUMBER='IN-25-04000',
             ANNOUNCEMENT_DATE='2025-08-05T08:00:00',
             INCIDENT_STATUS_EN=status,
             INCIDENT_STATUS_CN={'NEW':'最新情況','UPDATED':'更新情況','CLOSED':'完結'}[status],
             CONTENT_EN=' Original text \n')
    r.update(fields)
    return r


def capture(index, group_index=None, when='20250805-0810'):
    return {'bundle':'20250801.zip','index':str(index),
            'group':f'20250801.zip:{index if group_index is None else group_index}',
            'member':when+'-trafficnews.xml','fetch_time':when}


def test_copies_preserve_fetch_history_and_do_not_invent_coordinates():
    raw=message()
    before=deepcopy(raw)
    a,q,fs=clean_rows([raw],[capture(0),capture(1,0,when='20250805-0820')])
    assert raw==before
    assert len(a)==1 and not q and len(fs)==2
    assert a[0]['n_fetches']==2
    assert a[0]['CONTENT_EN']==before['CONTENT_EN']
    assert a[0]['LATITUDE']=='' and a[0]['LONGITUDE']==''
    assert not a[0]['location_text_available']


def test_distinct_messages_same_id_not_deduplicated_and_reversion_uses_copies():
    # NEW is captured again after CLOSED; canonical first-fetch order alone misses it.
    rows=[message(),message(1,'CLOSED')]
    a,q,fs=clean_rows(rows,[capture(0),capture(1,when='20250805-0815'),capture(2,0,when='20250805-0820')])
    assert len(a)==2 and len(fs)==3 and not q
    assert all('S13_STATUS_REAPPEARS_AFTER_CLOSED' in r['l2_rule'] for r in a)


def test_known_test_version_quarantined_but_observation_preserved():
    rows=[message(ID='118306',INCIDENT_NUMBER='IN-25-04137',CONTENT_EN='DR Testing')]
    a,q,fs=clean_rows(rows,[capture(0)])
    assert not a and len(q)==1 and not fs[0]['analysis_eligible']


def test_announcement_after_fetch_flagged_without_changing_time():
    raw=message(ANNOUNCEMENT_DATE='2025-08-05T09:00:00')
    a,_,_=clean_rows([raw],[capture(0)])
    assert 'S13_FETCH_BEFORE_ANNOUNCEMENT' in a[0]['l2_rule']
    assert a[0]['announced_at'].hour==9 and a[0]['first_seen_at'].hour==8


def test_reused_id_keeps_both_incident_numbers():
    a,_,_=clean_rows([message(),message(1,INCIDENT_NUMBER='IN-25-04001')],
                     [capture(0),capture(1)])
    assert len(a)==2 and all('S13_ID_REUSED' in r['l2_rule'] for r in a)


@pytest.mark.parametrize('change',[
    {'INCIDENT_STATUS_EN':'OTHER'}, {'INCIDENT_STATUS_CN':'错误'},
    {'ANNOUNCEMENT_DATE':'2025-02-30T08:00:00'}, {'ID':'no-id'},
    {'LOCATION_EN':None}, {'CONTENT_EN':'DR Testing'},
])
def test_unknown_or_malformed_records_fail_for_review(change):
    with pytest.raises(ValueError):
        clean_rows([message(**change)],[capture(0)])


def test_duplicate_business_id_is_allowed_but_duplicate_provenance_is_not():
    with pytest.raises(ValueError,match='duplicate L1'):
        clean_rows([message(),message()],[capture(0)])
