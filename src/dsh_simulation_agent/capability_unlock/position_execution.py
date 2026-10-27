"""Perforated-wall model adapter into the shared compiler and execution broker."""
from .sessions import native_for
import json,time
from dataclasses import replace
from pathlib import Path
from uuid import uuid4
from .resources import sha,digest,safe_path
def resolve_basic(c,task,session,snapshot_id,proposal,candidate,seconds):
    """Closed trusted producer into the existing compiler and stage_qualified."""
    from dsh_fluent.position_qualification import admit_basic
    from dsh_fluent.perforated_wall_position import FIELDS, transform
    from dsh_fluent.parameter_rules import resolve_parameters
    from dsh_fluent.metric_catalog import resolve_metrics
    from dsh_fluent.capability_registry import CapabilityRegistry
    from dsh_fluent.task_schema import SimulationTaskObject
    from dsh_fluent.mapping_schema import ResolvedTaskObject, ResolvedVariable, VariableBinding
    from dsh_fluent.experiment_orchestrator import compile_resolved_experiment
    gateway=native_for(c,task,session).require(task,session)
    entry=getattr(native_for(c,task,session),'basic_records',{}).get(snapshot_id)
    if not entry:raise ValueError('CURRENT_SERVER_NATIVE_BASIC_SNAPSHOT_REQUIRED')
    def admit(*unused):
        value=admit_basic(entry['folder'],allowed_root=c.workspace,task_id=task,session_id=session,
            code_sha256=c.code_identity(),generation=gateway.generation,trusted_receipts=entry['hashes'])
        binding=value['adapter']['native_evidence_binding']
        resources=c.resources(task)
        if (binding['resource_sha256']!=digest({k:sha(p) for k,p in resources.items() if p})
                or time.time()-json.loads((Path(entry['folder'])/'native-basic.json').read_text())['observed_at']>1800):
            raise ValueError('NATIVE_BASIC_RESOURCE_OR_FRESHNESS_CHANGED_RECOLLECT')
        return value
    admitted=admit();profile=admitted['profile'];sig=profile['signature']
    params={p.key:p for p in resolve_parameters(sig)};metrics={m.key:m for m in resolve_metrics(sig)}
    registry=CapabilityRegistry(profile,params,metrics)
    # The generic registry's strict polygon text must not misrepresent this
    # explicitly selected native-basic branch. No registration/admit rules change.
    registry._capabilities={k:(replace(v,required_model_capabilities=('native_basic_35_point_point','four_linked_position_components'),
        assumptions=('Fluent native tagging is required; enhanced per-hole mapping is NOT_VERIFIED',))
        if any(params[i].native_control and params[i].native_control.get('qualification',{}).get('policy')=='FLUENT_NATIVE_BASIC.v1'
               for i in v.available_parameter_ids) else v) for k,v in registry._capabilities.items()}
    intent=SimulationTaskObject.model_validate(proposal)
    if (intent.termination.max_trials!=2 or intent.termination.max_wall_time_seconds>seconds
            or intent.solver_requirements.iteration_extension_policy
            or intent.solver_requirements.initialization=='none' or len(intent.variables)!=4
            or intent.solver_requirements.thermal_guard or not intent.solver_requirements.residual_thresholds
            or not intent.solver_requirements.mass_balance_required):
        raise ValueError('TWO_POINT_FRESH_INITIALIZATION_RESIDUAL_MASS_AND_TIME_BUDGET_REQUIRED')
    target=metrics.get(intent.objective.metric_key)
    if (target is None or target.report_type!='surface-areaavg' or target.field_name!='temperature'
            or target.locations!=('wall-liner',) or target.unit!='K' or intent.objective.unit!='K'
            or intent.objective.direction!='minimize'):
        raise ValueError('EXACT_WALL_LINER_MEAN_STATIC_TEMPERATURE_K_REQUIRED')
    if not any(m.key in intent.diagnostic_metric_keys and m.report_type=='surface-facetmax'
               and m.field_name=='temperature' and m.locations==('wall-liner',) and m.unit=='K' for m in metrics.values()):
        raise ValueError('WALL_LINER_MAX_STATIC_TEMPERATURE_DIAGNOSTIC_REQUIRED')
    position={p.native_control['field']:p for p in params.values() if p.native_control
              and p.native_control.get('qualification',{}).get('policy')=='FLUENT_NATIVE_BASIC.v1'}
    if set(position)!=set(FIELDS) or {v.id for v in intent.variables}!=set(FIELDS):
        raise ValueError('USE_EXACT_FOUR_POSITION_COMPONENT_IDS')
    resolved=[]
    for v in intent.variables:
        p=position[v.id]
        if v.unit!=p.unit or v.initial_value!=p.default_value or v.minimum is None or v.maximum is None:
            raise ValueError('POSITION_UNIT_OR_CURRENT_INITIAL_VALUE_MISMATCH')
        p.validate_display_value(v.minimum,v.id);p.validate_display_value(v.maximum,v.id)
        resolved.append(ResolvedVariable(intent=v,executable=True,binding=VariableBinding(variable_id=v.id,
            classification='DIRECT',classification_reason='Current native-basic source receipt; enhanced mapping NOT_VERIFIED',
            candidate_parameter_ids=[p.key],confidence=1)))
    rt=ResolvedTaskObject(task=intent,variables=resolved,executable=True,capability_registry_version=registry.version)
    point0={v.id:v.initial_value for v in intent.variables}
    # Pure coordinate validation only; no import, native tagging or candidate PASS.
    transform(admitted['adapter'],candidate)
    return profile,registry,rt,point0,admit,position


def compile_basic(self,task,session,snapshot_id,proposal,candidate,seconds):
    from dsh_fluent.experiment_orchestrator import compile_resolved_experiment
    c=self.controller
    profile,registry,rt,point0,admit,position=resolve_basic(c,task,session,snapshot_id,proposal,candidate,seconds)
    gateway=native_for(c,task,session).require(task,session)
    template={'connection':{'job_endpoint':self._worker_endpoint(),
        'connect_kwargs':{'precision':'double','processor_count':2,'ui_mode':'no_gui','cleanup_on_exit':True,'start_timeout':180},
        'connect_timeout_seconds':240,'solve_timeout_seconds':seconds,'client_timeout_seconds':60,'tool_timeout_seconds':120},
        'optimization':{'max_attempts_per_trial':1,'trial_timeout_seconds':seconds/2,'heartbeat_seconds':2}}
    experiment=compile_resolved_experiment(template,profile,rt,registry,gateway.endpoint,task_id=task)
    pair=self.fixed_pair(experiment,[point0,candidate])
    output=c.workspace/'execution-artifacts'/uuid4().hex;output.mkdir(parents=True)
    artifact_paths={p['name']:str(output/(p['name']+'.cas.h5')) for p in pair}
    def bind(spec):
        contract={**spec.execution_contract,'execution_context_mode':'FRESH_CONTROLLED','native_basic_artifacts':artifact_paths,
            'native_basic_fixed_points':{p['name']:{position[k].key:v for k,v in p['parameters'].items()} for p in pair}}
        return replace(spec,connection=replace(spec.connection,reuse_existing_session=True),execution_contract=contract)
    experiment=replace(experiment,semantic_spec=bind(experiment.semantic_spec),native_spec=bind(experiment.native_spec))
    for target in artifact_paths.values():
        target=safe_path(c.workspace,target)
        if target.exists() or Path(str(target)[:-7]+'.dat.h5').exists():raise ValueError('NATIVE_BASIC_OUTPUT_MUST_BE_NEW')
    def evidence(*unused):
        value=admit();a=value['artifacts']
        return {'mapping':a['position-adapter.json'],'objective':a['profile.json'],'numerics':a['native-raw.json'],
                'model_ready':a['native-basic.json'],'native_marking':a['native-raw.json']}
    return self.stage_qualified(task,experiment,registry,independent_admission=evidence,fixed_points=[point0,candidate])


def inspect_if_supported(native,profile,resources,code_identity):
    """Qualify only the model family supported by this existing position adapter."""
    arrays=profile['signature'].get('native_controls',{}).get('position_arrays',[])
    if not any(a.get('hole_count')==35 for a in arrays):return None
    return native.basic_snapshot(resources=resources,code_identity=code_identity,context_id='scan-'+uuid4().hex)
