import numpy as np
import pandas as pd
import pytest

from src.clean.audit_d13 import metric_values, predict, ratios


def test_d13_uses_ratio_of_volume_totals_but_median_speed_ratios():
    train=pd.DataFrame(dict(source_month=['202405']*3,hour=[0]*3,
      date=['2024-05-01','2024-05-02','2024-05-03'],valid_o=[True]*3,valid_s=[True]*3,
      n_other_zero_volume=[0,0,3],n_other_volume_lt2=[2,0,3],
      speed_o=[60.,30.,0.],speed_s=[30.,30.,70.],
      volume_o=[3.,9.,0.],volume_s=[1.,9.,0.],
      occupancy_o=[3.,9.,0.],occupancy_s=[1.,9.,0.],
      sd_o=[4.,0.,2.],sd_s=[2.,0.,1.]))
    p=ratios(train)
    assert p.r_volume.iloc[0]==pytest.approx(10/12)
    assert p.r_speed.iloc[0]==pytest.approx(.75)
    assert p.r_sd.iloc[0]==pytest.approx(.5)
    test=pd.DataFrame(dict(source_month=['202405'],hour=[0],fold=[2],
                          speed_o=[50.],volume_o=[12.],occupancy_o=[12.],sd_o=[0.]))
    m,pred=predict(test,p,'d13')
    assert m.fold.tolist()==[2]
    assert pred['speed'][0]==pytest.approx(37.5)
    assert pred['volume'][0]==pytest.approx(10)
    assert pred['sd'][0]==0


def test_audit_metrics_disclose_unavailable_predictions():
    result=metric_values(np.array([10.,20.,30.]),np.array([12.,17.,np.nan]))
    assert result['n']==2 and result['n_unavailable']==1
    assert result['mae']==2.5 and result['bias']==-.5
    assert result['rmse']==pytest.approx(np.sqrt(6.5))
