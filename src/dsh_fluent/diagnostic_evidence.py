"""Offline reducers for future native diagnostic exports. Never starts a solver."""
import math


def finite(values):
    if any(type(x) not in (int,float) or not math.isfinite(x) for x in values):
        raise ValueError('FINITE_MEASURED_VALUES_REQUIRED')


def split_transport(mass,enthalpy,*,positive_direction):
    """Per-face kg/s, J/kg. Enthalpy sign never determines flow direction."""
    if not mass or len(mass)!=len(enthalpy):raise ValueError('PAIRED_NATIVE_FACE_DATA_REQUIRED')
    if positive_direction not in ('outward','inward'):raise ValueError('NATIVE_SIGN_CONVENTION_REQUIRED')
    finite([*mass,*enthalpy]);sign=1 if positive_direction=='outward' else -1
    flux=[sign*m for m in mass]
    return dict(mass_out=sum(max(m,0) for m in flux),mass_in=-sum(min(m,0) for m in flux),
                enthalpy_out=sum(max(m,0)*h for m,h in zip(flux,enthalpy)),
                enthalpy_in=-sum(min(m,0)*h for m,h in zip(flux,enthalpy)))


def scope_records(records,*,native_start,actual_added):
    """Return only measured current-Job records; completeness is explicit."""
    if type(native_start) is not int or type(actual_added) is not int or actual_added<0:
        raise ValueError('VERIFIED_JOB_COUNTERS_REQUIRED')
    rows={}
    for row in records:
        n=row['native_iteration']
        if type(n) is not int:raise ValueError('INTEGER_NATIVE_INDEX_REQUIRED')
        if native_start<n<=native_start+actual_added:
            if n in rows and rows[n]!=row:raise ValueError('CONFLICTING_NATIVE_SAMPLE')
            rows[n]=row
    return dict(records=[dict(rows[n],added_iteration=n-native_start) for n in sorted(rows)],
                complete=len(rows)==actual_added,missing_count=actual_added-len(rows))


def hotspots(cells,*,reported_max,tolerance=1e-8):
    if not cells:raise ValueError('CELL_CENTERED_NATIVE_EXPORT_REQUIRED')
    finite([reported_max,tolerance,*[r['temperature'] for r in cells]])
    if tolerance<0:raise ValueError('NONNEGATIVE_TOLERANCE_REQUIRED')
    if abs(max(r['temperature'] for r in cells)-reported_max)>tolerance:
        raise ValueError('NATIVE_OBJECTIVE_AND_FIELD_MISMATCH')
    result=[]
    for r in cells:
        if abs(r['temperature']-reported_max)<=tolerance:
            if len(r['center'])!=3:raise ValueError('THREE_COORDINATES_REQUIRED')
            finite(r['center']);result.append(r)
    return result
