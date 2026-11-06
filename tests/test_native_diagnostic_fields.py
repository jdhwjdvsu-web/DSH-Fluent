"""Fake API boundary tests. No Fluent process, iteration or scientific result."""
from types import SimpleNamespace as NS
import sys
import types
import numpy as np
import pytest
from dsh_fluent.native_diagnostic_fields import snapshot,prepare


@pytest.fixture
def native(monkeypatch):
    # Keep independent of the host SDK version; the real 26.1 requests have
    # separate zero-iteration receipts, not this fake namespace.
    module=types.ModuleType('ansys.fluent.core.fields.field_data_interfaces')
    module.ScalarFieldDataRequest=lambda **kw:NS(**kw)
    monkeypatch.setitem(sys.modules,module.__name__,module)
    names=[f'outlet{i}' for i in range(7)]
    profile={'outlets':names,'heater_walls':[{'name':'wall','zone_id':20,'shadow':'shadow','neighbor_kind':'fluid'}],
             'heater_zone':'heater','temperature_max_report':'max','enthalpy_definition':'SV_H_NATIVE_F_H_STATIC'}
    values={}
    for name in names:
        values.update({('SV_FLUX',name):[2.,-1.],('SV_H',name):[-10.,20.],('SV_AREA',name):[1,0,0,1,0,0]})
    values.update({('SV_AREA','wall'):[2,0,0],('SV_HEAT_FLUX','wall'):[-8.],('SV_HEAT_FLUX','shadow'):[7.9],
                   ('SV_T','heater'):[330.],('SV_CENTROID','heater'):[.25,.25,.25]})
    units={key:NS(get_state=lambda u=unit:{'unit_name':u,'scale_factor':1.,'offset':0.}) for key,unit in
           [('mass-flow','kg/s'),('specific-energy','J/kg'),('heat-flux','W/m^2'),('length','m'),('temperature','K')]}
    class Item:
        def __init__(self,state):self.state=state
        def get_state(self):return self.state
    class Definitions(dict):
        def get_object_names(self):return list(self)
        def __setitem__(self,key,state):super().__setitem__(key,Item(state))
    definitions=NS(flux=Definitions(),surface=Definitions(),
        compute=lambda report_defs:[{k:([330.,'K'] if k=='max' else [-1.,'kg/s'] if 'mass' in k else [-4.,'W/m^2']) for k in report_defs}])
    mesh=NS(nodes=[NS(x=x,y=y,z=z) for x,y,z in [(0,0,0),(1,0,0),(0,1,0),(0,0,1)]],
            elements=[NS(_id=42541,element_type=NS(value=2),node_indices=[0,1,2,3])])
    zones={name:NS(zone_type='pressure-outlet',zone_id=i+1) for i,name in enumerate(names)}
    zones.update(wall=NS(zone_id=20),heater=NS(zone_id=2))
    solver=NS(settings=NS(setup=NS(general=NS(units_settings=NS(units=units))),solution=NS(report_definitions=definitions)),
        fields=NS(solution_variable_info=NS(get_zones_info=lambda:zones),
            solution_variable_data=NS(get_data=lambda variable_name,zone_names:{zone_names[0]:np.array(values[variable_name,zone_names[0]])}),
            field_data=NS(get_mesh=lambda _:mesh,get_field_data=lambda req:{req.surfaces[0]:np.array([-4.] if req.field_name=='heat-flux' else [-9.,21.])})),
        rp_vars=lambda _:298.15)
    prepare(solver,profile)
    return solver,profile,values,mesh


def test_seven_faces_split_by_mass_not_enthalpy_and_heat_is_single_side(native):
    solver,p,_,_=native;r=snapshot(solver,p)
    assert len(r['outlets'])==7
    for outlet in r['outlets']:
        assert (outlet['mass_out'],outlet['mass_in'])==(2,1)
        assert (outlet['static_enthalpy_out'],outlet['static_enthalpy_in'])==(-20,20)
        assert outlet['solver_advective_energy_flux_status'].startswith('EVIDENCE_INCOMPLETE')
    assert len(r['heater_walls'])==1
    wall=r['heater_walls'][0]
    assert wall['outward_heat_rate']==8 and wall['face_heat_flux']==[-4.]
    assert wall['shadow_excluded']=='shadow' and wall['shadow_pair_imbalance_W']!=0
    assert r['hotspots']['cells'][0]['cell_id']==42541


def test_definition_continuity_never_recreates_missing_extension_report(native):
    solver,p,_,_=native
    prepare(solver,p,continuation=True)
    del solver.settings.solution.report_definitions.flux['vp-native-mass-0']
    with pytest.raises(ValueError,match='MISSING_ON_CONTINUATION'):prepare(solver,p,continuation=True)


@pytest.mark.parametrize('problem',['net-sign','units','nan','cell-id','shadow','hotspot-temperature','non-tetra'])
def test_invalid_native_evidence_fails_closed(native,problem):
    solver,p,values,mesh=native
    if problem=='net-sign':values['SV_FLUX','outlet0']=[-2.,1.]
    if problem=='units':solver.settings.setup.general.units_settings.units['mass-flow'].get_state=lambda:{'unit_name':'g/s','scale_factor':1000.,'offset':0.}
    if problem=='nan':values['SV_H','outlet0']=[float('nan'),1.]
    if problem=='cell-id':mesh.elements.append(mesh.elements[0])
    if problem=='shadow':p['heater_walls'].append(p['heater_walls'][0])
    if problem=='hotspot-temperature':values['SV_T','heater']=[331.]
    if problem=='non-tetra':mesh.elements[0].element_type.value=3
    with pytest.raises(ValueError):snapshot(solver,p)
