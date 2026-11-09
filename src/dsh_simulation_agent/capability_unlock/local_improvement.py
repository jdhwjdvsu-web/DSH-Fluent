"""Same-policy temperature improvement from independent Gate-qualified solves."""
from dsh_fluent.scientific_validation import repeatability_analysis
from dsh_fluent.verification import verification_is_trusted

from .fixed_grid import BASELINES


def assess(rows, history, proof, winner, floor):
    baseline = history['baseline']
    repeats = [r for r in rows if r['name'] in BASELINES and r['qualification']=='PASS']
    result = {'status':'IMPROVEMENT_NOT_RESOLVED', 'verified':False,
              'engineering_status':'NOT_EVALUATED_NO_APPROVED_THRESHOLD',
              'previous_fit':history['previous_response_fit'],
              'baseline_reference':baseline['historical_provenance'],
              'baseline_temperatures_K':[baseline['objective_value'], *(r['objective_value'] for r in repeats)]}
    best = next((r for r in rows if r['parameters']==winner and r['qualification']=='PASS'
                 and r['name'] not in BASELINES),None)
    if len(repeats)!=2 or not best or not verification_is_trusted(proof or {},winner,best['objective_value']):
        return {**result,'numerical_status':'NOT_EVALUATED','reason':'Missing qualified independent repeats'}
    policy = {'replicate_count':3, 'engineering_meaningful_threshold_K':None,
              'numerical_resolution_threshold':{'floor_K':floor},
              'stopping_policy':{'baseline_repeatability_abnormal_range_K':floor}}
    all_baselines = [baseline,*repeats]
    stats = repeatability_analysis(policy,[{'role':'baseline_replicate','gate_status':'PASS',
        'integrity_pass':True,'Tmax_K':r['objective_value']} for r in all_baselines])
    def span(row):
        return next(c['details']['temperature_spans_K']['heater_max_temperature']
                    for c in row['gate']['checks'] if c['name']=='thermal_window')
    stationarity = max(span(r) for r in [*all_baselines,best,proof])
    candidates = [best['objective_value'],proof['verification_objective']]
    delta = stats['mean_Tmax_K']-sum(candidates)/2
    bound = stats['numerical_comparison_bound_K']
    numerical = ('NOT_EVALUATED_BASELINE_REPEATABILITY' if not stats['baseline_repeatability_verified']
                 else 'RESOLVED_IMPROVEMENT' if delta>bound and delta>stationarity
                 else 'NOT_RESOLVED_OR_AMBIGUOUS')
    return {**result,'numerical_status':numerical,'candidate_temperatures_K':candidates,
            'baseline_repeatability':stats,'delta_K':delta,'same_policy_comparison_bound_K':bound,
            'stationarity_screen_K':stationarity,
            'reason':'Engineering improvement requires a predeclared engineering threshold and independent numerical-error evidence; empirical repeatability only resolves differences under the approved solver policy.'}
