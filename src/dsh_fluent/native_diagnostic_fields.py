"""Qualified 26.1 SVAR/field-data reads; no expressions, UDFs or iterations."""
import math


def _same(a,b,rtol=1e-7,atol=1e-9):
    return abs(a-b)<=atol+rtol*max(abs(a),abs(b))


def _number(raw,name):
    merged={}
    for row in raw:merged.update(row)
    return float(merged[name][0]),merged[name][1]


def prepare(solver,profile,continuation=False):
    definitions=solver.settings.solution.report_definitions
    for i,name in enumerate(profile['outlets']):
        key=f'vp-native-mass-{i}'
        desired={'report_type':'flux-massflow','boundaries':[name]}
        if key not in definitions.flux.get_object_names():
            if continuation:raise ValueError('NATIVE_REPORT_MISSING_ON_CONTINUATION')
            definitions.flux[key]=desired
        state=definitions.flux[key].get_state()
        if any(state[k]!=v for k,v in desired.items()):raise ValueError('MASS_REPORT_CHANGED')
    for i,wall in enumerate(profile['heater_walls']):
        key=f'vp-native-wall-{i}'
        desired={'report_type':'surface-areaavg','field':'heat-flux','surface_names':[wall['name']]}
        if key not in definitions.surface.get_object_names():
            if continuation:raise ValueError('NATIVE_REPORT_MISSING_ON_CONTINUATION')
            definitions.surface[key]=desired
        state=definitions.surface[key].get_state()
        if any(state[k]!=v for k,v in desired.items()):raise ValueError('WALL_REPORT_CHANGED')


def snapshot(solver,profile):
    from ansys.fluent.core.fields.field_data_interfaces import ScalarFieldDataRequest
    units={}
    for key,unit in [('mass-flow','kg/s'),('specific-energy','J/kg'),('heat-flux','W/m^2'),('length','m'),('temperature','K')]:
        value=solver.settings.setup.general.units_settings.units[key].get_state()
        if value['unit_name']!=unit or value['scale_factor']!=1.0 or value['offset']!=0.0:raise ValueError('UNQUALIFIED_NATIVE_UNITS:'+key)
        units[key]=value
    def field(name,zone):
        values=solver.fields.solution_variable_data.get_data(variable_name=name,zone_names=[zone])[zone].tolist()
        if not all(math.isfinite(v) for v in values):raise ValueError('NONFINITE_NATIVE_FIELD')
        return values
    def scalar(name,zone):
        return solver.fields.field_data.get_field_data(ScalarFieldDataRequest(field_name=name,surfaces=[zone],node_value=False,boundary_value=True))[zone].tolist()
    def compute(name):return _number(solver.settings.solution.report_definitions.compute(report_defs=[name]),name)
    result={'status':'API_QUALIFIED_SNAPSHOT','scope':'NATIVE_STATE_SNAPSHOT_NOT_PHYSICAL_TIME','units':units,'outlets':[],'heater_walls':[]}
    result['enthalpy_reference_temperature_K']=float(solver.rp_vars('material/enthalpy-reference-temperature'))
    zones=solver.fields.solution_variable_info.get_zones_info()
    for i,name in enumerate(profile['outlets']):
        if zones.get(name).zone_type!='pressure-outlet':raise ValueError('OUTLET_TYPE_CHANGED')
        mass=field('SV_FLUX',name);enthalpy=field('SV_H',name);areas=field('SV_AREA',name)
        if not mass or len(mass)!=len(enthalpy) or len(areas)!=3*len(mass):raise ValueError('NATIVE_FACE_ARRAY_MISMATCH')
        reference=scalar('enthalpy',name)
        if len(reference)!=len(enthalpy) or not all(math.isfinite(v) for v in reference):raise ValueError('NATIVE_ENTHALPY_FIELD_MISMATCH')
        enthalpy_qualified=profile.get('enthalpy_definition')=='SV_H_NATIVE_F_H_STATIC'
        if not enthalpy_qualified:raise ValueError('UNQUALIFIED_FACE_ENTHALPY_DEFINITION')
        net,unit=compute(f'vp-native-mass-{i}')
        if unit!='kg/s' or not _same(sum(mass),-net,rtol=1e-10,atol=1e-12):raise ValueError('NATIVE_FLUX_SIGN_OR_UNITS_MISMATCH')
        result['outlets'].append({'name':name,'zone_id':zones.get(name).zone_id,'face_count':len(mass),
            'mass_sign':'outward_positive; native net report inward_positive','mass_unit':'kg/s','enthalpy_unit':'J/kg','advective_enthalpy_unit':'W',
            'enthalpy_status':'QUALIFIED_STORED_STATIC_ONLY',
            'enthalpy_definition':'native stored F_H / SV_H; not the postprocessed enthalpy field',
            'solver_advective_energy_flux_status':'EVIDENCE_INCOMPLETE; stored static enthalpy is not independently verified as the solver energy face flux',
            'postprocessed_face_enthalpy':reference,
            'postprocessing_max_abs_difference_J_kg':max(abs(a-b) for a,b in zip(reference,enthalpy)),
            'native_mass_report':net,'mass_out':sum(max(v,0) for v in mass),'mass_in':-sum(min(v,0) for v in mass),
            'static_enthalpy_out':sum(max(m,0)*h for m,h in zip(mass,enthalpy)) if enthalpy_qualified else None,
            'static_enthalpy_in':-sum(min(m,0)*h for m,h in zip(mass,enthalpy)) if enthalpy_qualified else None,
            'raw_face_mass':mass,'raw_face_enthalpy':enthalpy,'raw_face_area_vectors':areas})
    used=set()
    for i,wall in enumerate(profile['heater_walls']):
        name=wall['name'];shadow=wall['shadow']
        if name in used or shadow in used:raise ValueError('WALL_SHADOW_DOUBLE_COUNT')
        used.update([name,shadow])
        if zones.get(name).zone_id!=wall['zone_id']:raise ValueError('WALL_IDENTITY_CHANGED')
        areas=field('SV_AREA',name);heat=field('SV_HEAT_FLUX',name)
        area=[math.sqrt(sum(x*x for x in areas[i:i+3])) for i in range(0,len(areas),3)]
        if len(area)!=len(heat) or any(a<=0 for a in area):raise ValueError('INVALID_FACE_AREA')
        q=[h/a for h,a in zip(heat,area)]
        native_q=scalar('heat-flux',name)
        if len(native_q)!=len(q) or not all(_same(a,b,rtol=1e-5,atol=1e-4) for a,b in zip(q,native_q)):raise ValueError('WALL_FLUX_DEFINITION_MISMATCH')
        avg,unit=compute(f'vp-native-wall-{i}')
        if unit!='W/m^2' or not _same(sum(heat)/sum(area),avg):raise ValueError('WALL_FLUX_UNITS_MISMATCH')
        shadow_heat=field('SV_HEAT_FLUX',shadow)
        shadow_imbalance=sum(heat)+sum(shadow_heat)
        result['heater_walls'].append({'name':name,'shadow_excluded':shadow,'zone_id':wall['zone_id'],'neighbor_kind':wall['neighbor_kind'],
            'shadow_pair_imbalance_W':shadow_imbalance,'shadow_native_heat_rate_W':sum(shadow_heat),
            'native_sign':'positive_into_selected_cell_zone','face_heat_rate_unit':'W','heat_flux_unit':'W/m^2',
            'heat_rate_native':sum(heat),'outward_heat_rate':-sum(heat),'area_m2':sum(area),'area_average_heat_flux':avg,'face_heat_flux':q})
    heater=profile['heater_zone'];temperature=field('SV_T',heater);centroid=field('SV_CENTROID',heater)
    mesh=solver.fields.field_data.get_mesh(heater)
    if len(centroid)!=3*len(temperature) or len(mesh.elements)!=len(temperature):raise ValueError('CELL_ARRAY_MISMATCH')
    centers=[]
    for element in mesh.elements:
        if int(getattr(element.element_type,'value',element.element_type))!=2 or len(element.node_indices)!=4:raise ValueError('CELL_ID_MAPPING_REQUIRES_QUALIFIED_TETRA_MESH')
        nodes=[mesh.nodes[n] for n in element.node_indices]
        centers.append(([sum(getattr(n,axis) for n in nodes)/4 for axis in ['x','y','z']],int(element._id)))
    peak=max(temperature);report,unit=compute(profile['temperature_max_report'])
    if unit!='K' or not _same(peak,report,rtol=0,atol=1e-9):raise ValueError('VOLUME_MAX_AND_CELL_FIELD_MISMATCH')
    matches=[]
    for i,t in enumerate(temperature):
        if abs(t-peak)>1e-10:continue
        point=centroid[3*i:3*i+3]
        ids=[gid for xyz,gid in centers if max(abs(a-b) for a,b in zip(xyz,point))<1e-10]
        if len(ids)!=1:raise ValueError('AMBIGUOUS_CELL_ID_CENTROID_MATCH')
        matches.append({'cell_id':ids[0],'center_m':point,'temperature_K':t,'zone_id':zones.get(heater).zone_id})
    result['hotspots']={'temperature_K':peak,'native_volume_max_K':report,'cells':matches,'id_method':'native Mesh element IDs matched by tetra centroid; SV_C_INDEX is not used'}
    return result
