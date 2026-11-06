"""Synthetic face exports only; no claims of native Fluent capability acceptance."""
import pytest
from dsh_fluent.diagnostic_evidence import split_transport,scope_records,hotspots


def test_signed_enthalpy_is_not_flow_direction():
    assert split_transport([2,-1],[-10,20],positive_direction='outward')==dict(mass_out=2,mass_in=1,enthalpy_out=-20,enthalpy_in=20)
    assert split_transport([-2,1],[-10,20],positive_direction='inward')['mass_out']==2


@pytest.mark.parametrize('mass,h,direction',[([],[],'outward'),([1],[1,2],'outward'),([1],[2],'unknown'),([float('nan')],[1],'outward'),([True],[1],'outward')])
def test_missing_or_nonfinite_is_never_zero(mass,h,direction):
    with pytest.raises(ValueError):split_transport(mass,h,positive_direction=direction)


def test_full_base_extension_and_early_stop_scope():
    rows=[{'native_iteration':i,'temperature':300.0} for i in range(2500,3751)]
    base=scope_records(rows,native_start=2500,actual_added=1000)
    assert base['complete'] and len(base['records'])==1000 and base['records'][0]['added_iteration']==1
    extended=scope_records(rows,native_start=2500,actual_added=1250)
    assert extended['complete'] and extended['records'][-1]['added_iteration']==1250
    assert scope_records(rows[:500],native_start=2500,actual_added=1000)['missing_count']==501
    assert scope_records(rows+rows,native_start=2500,actual_added=1000)==base


def test_hotspot_ties_and_field_mismatch():
    cells=[{'cell_id':1,'temperature':330.,'center':[0,0,0]},{'cell_id':2,'temperature':330.,'center':[1,0,0]}]
    assert len(hotspots(cells,reported_max=330.))==2
    with pytest.raises(ValueError):hotspots(cells,reported_max=331.)
