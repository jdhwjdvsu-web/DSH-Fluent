"""Model-derived plans over the existing compiler, mapping engine and broker.

No model name, surface name or Case identity selects an execution route here.
Scientific presets are data, matched to immutable input identities.
"""
from .sessions import native_for
from .diagnostic_workflow import request as diagnostic_request, reference_solver, KEY as DIAGNOSTIC_KEY
from . import fixed_grid
import json
import math
import time
from dataclasses import replace, asdict
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_serializer
from typing import Literal
from dsh_fluent.capability_registry import CapabilityRegistry
from dsh_fluent.parameter_rules import resolve_parameters
from dsh_fluent.metric_catalog import resolve_metrics
from dsh_fluent.mapping_schema import ResolvedTaskObject, ResolvedVariable, VariableBinding
from dsh_fluent.mapping_runtime import validate_mapping_spec, apply_mapping
from dsh_fluent.task_schema import SimulationTaskObject
from dsh_fluent.experiment_orchestrator import compile_resolved_experiment
from dsh_fluent.pre_simulation.variables import build_registered_mapping_spec
from .resources import sha, digest, safe_path


class PlanObject(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    proposal: dict
    bindings: dict[str, dict] = Field(default_factory=dict, description='One entry per proposal variable ID. XY inlet angle: {"kind":"inlet_direction_angle_xy","object_name":"actual native inlet name"}. Direct scalar: {"kind":"direct","parameter_id":"actual scanned parameter key"}. Do not use a DSL mapping ID as kind. Preserve existing fixed physical conditions rather than inventing unregistered controls.')
    mode: str = Field(default='optimization', pattern='^(optimization|fixed_points)$')
    points: list[dict[str, float]] | None = None
    verify_best: bool = True
    seconds: int = Field(ge=1, le=14400)
    prior: str = Field(default='NONE', pattern='^NONE$')
    temperature_history_scope: Literal['window','full'] = 'window'

    @model_serializer(mode='wrap')
    def preserve_legacy_shape(self,handler):
        value=handler(self)
        if self.temperature_history_scope=='window':value.pop('temperature_history_scope',None)
        return value


def generation(native):
    gateway = native.require(native.task, native.session)
    return list((gateway.owned_mutation or {}).get('generation', gateway.generation))


def registry(profile):
    return CapabilityRegistry(profile, {p.key:p for p in resolve_parameters(profile['signature'])},
                              {m.key:m for m in resolve_metrics(profile['signature'])})


def angle_groups(parameters):
    groups = {}
    for p in parameters.values():
        if p.rule_id in {'flow_direction_x','flow_direction_y','flow_direction_z'}:
            groups.setdefault((p.collection_path,p.object_name), {})[p.rule_id[-1]] = p
    return groups


def angle_initial(group):
    if set(group) != set('xyz'):
        raise ValueError('COMPLETE_READABLE_XYZ_REQUIRED')
    x,y,z = (group[k].default_value for k in 'xyz')
    if abs(z)>1e-9 or not math.isclose(x*x+y*y,1,abs_tol=1e-6):
        raise ValueError('ACTIVE_UNIT_XY_DIRECTION_REQUIRED')
    return math.degrees(math.atan2(y,x))


def preset_for(root, resources):
    case_match=False
    for path in sorted((root/'config/fluent/scientific-presets').glob('*.json')):
        item=json.loads(path.read_text(encoding='utf-8')); spec=item['spec']
        if spec['connection']['baseline_sha256'] != sha(resources['case']):continue
        case_match=True
        guard=spec['solver'].get('thermal_guard')
        if guard and (not resources.get('data') or sha(resources['data'])!=guard['data_sha256']):
            continue
        return {'path':str(path),'sha256':sha(path),'spec':spec}
    if case_match:raise ValueError('SCIENTIFIC_PRESET_DATA_IDENTITY_MISMATCH')
    return None


def validate_preset_solver(expected,actual,*,bounded_diagnostic=False):
    """Preserve scientific Gates while honoring a reviewed finite iteration count.

    Reference extension limits are an upper bound, not an instruction to silently
    replace an explicitly reviewed fixed-count run with the old default count.
    """
    for key in ('initialization','residual_thresholds'):
        if actual.get(key)!=expected.get(key):raise ValueError('SCIENTIFIC_PRESET_SOLVER_CONTRACT_CHANGED:'+key)
    extension=actual.get('iteration_extension_policy')
    reference=expected.get('iteration_extension_policy')
    if extension is not None and extension!=reference:
        if not (bounded_diagnostic and reference):
            raise ValueError('SCIENTIFIC_PRESET_SOLVER_CONTRACT_CHANGED:iteration_extension_policy')
        from dsh_fluent.iteration_extension import IterationExtensionPolicy
        bounded=IterationExtensionPolicy.model_validate(extension).model_dump()
        limit=bounded['maximum_iterations']
        if (limit>reference['maximum_iterations'] or
                {**bounded,'maximum_iterations':reference['maximum_iterations'],'digest':reference['digest']}!=reference):
            raise ValueError('SCIENTIFIC_PRESET_SOLVER_CONTRACT_CHANGED:iteration_extension_policy')
    if actual.get('iterations')!=expected.get('iterations'):
        count=actual.get('iterations');maximum=(reference or {}).get('maximum_iterations',expected['iterations'])
        window=(expected.get('thermal_guard') or {}).get('window',0)
        if extension is not None or type(count) is not int or not window<count<=maximum or count<expected['iterations']:
            raise ValueError('SCIENTIFIC_PRESET_ITERATIONS_OUTSIDE_QUALIFIED_BUDGET')


def collect_snapshot(native, *, resources, code_identity):
    from dsh_fluent.model_introspection import build_introspection_code, MARKER
    from dsh_fluent.model_profile import PROFILE_SCHEMA
    code=build_introspection_code(strict_read_only=True).replace(repr(MARKER),repr('UNLOCK_RESULT='))
    # Observe display-unit scaling rather than inferring Kelvin from energy being enabled.
    units="try:\n    __vp_model['native_temperature_unit']=solver.settings.setup.general.units_settings.units['temperature'].get_state()\nexcept Exception as error:\n    __vp_model['warnings'].append('temperature units: '+str(error)[:160])\n"
    code=code.replace("print('UNLOCK_RESULT='",units+"print('UNLOCK_RESULT='")
    receipt=native.host(code)
    signature=receipt['value']
    if not isinstance(signature,dict) or not signature.get('dimension') or not signature.get('fluent_version'):
        raise ValueError('INCOMPLETE_NATIVE_MODEL_SCAN')
    profile={'schema_version':PROFILE_SCHEMA,'model_id':'scan-'+uuid4().hex,
        'case_file':resources['case'],'case_sha256':sha(resources['case']),
        'dimension':signature['dimension'],'fluent_version':signature['fluent_version'],
        'product_version':signature.get('product_version'),'signature':signature,
        'signature_sha256':digest(signature)}
    reg=registry(profile)
    profile['parameter_candidates']=[asdict(p) for p in reg.parameters.values()]
    profile['metric_candidates']=[asdict(m) for m in reg.metrics.values()]
    folder=native.workspace/'native-scans'/uuid4().hex;folder.mkdir(parents=True)
    record={'profile':profile,'task':native.task,'session':native.session,'code':code_identity,
        'generation':generation(native),'resources':{k:sha(p) for k,p in resources.items()},
        'observed_at':time.time(),'raw_path':receipt['evidence'],'raw_sha256':receipt['sha256']}
    path=folder/'snapshot.json';path.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    identifier=sha(path)
    if not hasattr(native,'scan_records'):native.scan_records={}
    native.scan_records[identifier]={'path':str(path),'sha256':identifier}
    return {'snapshot_id':identifier,'profile':profile,'snapshot_path':str(path),
        'angle_controls':[{'collection':key[0],'object_name':key[1],'initial_angle_deg':angle_initial(g),
            'coordinate_convention':'XY Cartesian; +X zero; counter-clockwise positive; Z=0',
            'native_parameter_ids':[g[a].key for a in 'xyz']} for key,g in angle_groups(reg.parameters).items()
            if set(g)==set('xyz') and abs(g['z'].default_value)<1e-9]}


def current_snapshot(controller, task, session, identifier):
    native=native_for(controller,task,session)
    entry=getattr(native,'scan_records',{}).get(identifier)
    if not entry:raise ValueError('CURRENT_NATIVE_SNAPSHOT_REQUIRED_CALL_SIMULATION_SCAN')
    path=safe_path(controller.workspace,entry['path'],exists=True)
    if sha(path)!=entry['sha256']:raise ValueError('NATIVE_SNAPSHOT_CHANGED')
    item=json.loads(path.read_text(encoding='utf-8'))
    if (item['task']!=task or item['session']!=session or item['code']!=controller.code_identity()
            or item['generation']!=generation(native) or time.time()-item['observed_at']>1800
            or item['resources']!={k:sha(p) for k,p in controller.resources(task).items()}
            or sha(safe_path(controller.evidence,item['raw_path'],exists=True))!=item['raw_sha256']):
        raise ValueError('NATIVE_SNAPSHOT_STALE_RESCAN')
    return item,path


def mapping_contract(value):
    proposal=value['proposal'];diagnostic=diagnostic_request(value['bindings'])
    if fixed_grid.request(value):
        return {'fixed_grid_plan': PlanObject.model_validate(value).model_dump(mode='json')}
    return {'variables':proposal['variables'],'objective':proposal['objective'],'bindings':value['bindings'],
            **({'diagnostic':diagnostic,'points':value.get('points'),'solver_requirements':proposal.get('solver_requirements')} if diagnostic else {})}


def verify_mapping(controller, task, session, snapshot_id, plan_object):
    plan=PlanObject.model_validate(plan_object)
    if snapshot_id in getattr(native_for(controller,task,session),'basic_records',{}):
        from .position_execution import resolve_basic
        if not plan.points or len(plan.points)!=2:raise ValueError('POSITION_FIXED_PAIR_REQUIRED')
        _,_,resolved,_,_,_=resolve_basic(controller,task,session,snapshot_id,plan.proposal,plan.points[1],plan.seconds)
        return {'status':'NATIVE_BASIC_REGISTERED_MAPPING_VALIDATED','resolved':resolved.model_dump(mode='json'),
                'write_readback':'Existing position adapter and Runner verify every write; enhanced mapping NOT_VERIFIED'}
    snapshot,_=current_snapshot(controller,task,session,snapshot_id)
    intent=SimulationTaskObject.model_validate(plan.proposal)
    if plan.temperature_history_scope=='full' and intent.solver_requirements.iteration_extension_policy is not None:
        raise ValueError('FULL_TEMPERATURE_HISTORY_REQUIRES_FIXED_ITERATIONS')
    resolved,reg=resolve_mapping(intent,plan.bindings,snapshot['profile'])
    return {'status':'NATIVE_SCAN_AND_REGISTERED_MAPPING_VALIDATED',
            'resolved':resolved.model_dump(mode='json'),
            'coordinate_convention':'Registered adapter coordinates; XY angle: +X zero, CCW positive, Z=0',
            'write_readback':'Runner validates native writes before every solve; no solve performed by mapping review'}


def resolve_mapping(intent, bindings, profile):
    reg=registry(profile)
    diagnostic_request(bindings)
    bindings={k:v for k,v in bindings.items() if k not in {DIAGNOSTIC_KEY,fixed_grid.KEY}}
    if set(bindings)!=set(v.id for v in intent.variables):raise ValueError('EXACT_VARIABLE_BINDINGS_REQUIRED')
    variables=[];mappings=[];selected=set()
    for v in intent.variables:
        b=bindings[v.id]
        if b.get('kind') in {'inlet_direction_angle_xy','diagnostic_inlet_direction_angle_xy'}:
            if set(b)-{'kind','object_name','collection'}:raise ValueError('UNKNOWN_ANGLE_BINDING_FIELD')
            groups=[g for (collection,name),g in angle_groups(reg.parameters).items()
                    if name==b['object_name'] and (not b.get('collection') or collection==b['collection'])]
            if len(groups)!=1:raise ValueError('UNAMBIGUOUS_NATIVE_INLET_REQUIRED')
            group=groups[0];initial=angle_initial(group)
            if v.unit!='deg' or v.initial_value is None or not math.isclose(v.initial_value,initial,abs_tol=1e-7):
                raise ValueError('ANGLE_ZERO_OR_INITIAL_VALUE_DIFFERS_FROM_NATIVE')
            if v.minimum is None or v.maximum is None or not -180<=v.minimum<=initial<=v.maximum<=180:
                raise ValueError('ANGLE_DOMAIN_OUTSIDE_REGISTERED_XY_MAPPING')
            ids=[group[a].key for a in 'xyz']
            mapping=build_registered_mapping_spec('inlet_direction_angle_xy.v1',ids,reg.parameters,variable_id=v.id)
            errors=validate_mapping_spec(mapping,intent,reg)
            if errors:raise ValueError('; '.join(errors))
            mappings.append(mapping);kind='MAPPED_PROXY';mapping_id=mapping.mapping_id
        elif b.get('kind')=='direct':
            if set(b)!={'kind','parameter_id'}:raise ValueError('EXACT_DIRECT_BINDING_REQUIRED')
            p=reg.parameters[b['parameter_id']];ids=[p.key];kind='DIRECT';mapping_id=None
            if v.unit!=p.unit or v.initial_value!=p.default_value:raise ValueError('DIRECT_UNIT_OR_INITIAL_VALUE_MISMATCH')
            p.validate_display_value(v.minimum,v.id);p.validate_display_value(v.maximum,v.id)
        else:raise ValueError('REGISTERED_MODEL_ADAPTER_REQUIRED')
        if selected.intersection(ids):raise ValueError('INDEPENDENT_VARIABLES_CANNOT_WRITE_THE_SAME_NATIVE_PARAMETER')
        selected.update(ids)
        variables.append(ResolvedVariable(intent=v,mapping_id=mapping_id,executable=True,
            binding=VariableBinding(variable_id=v.id,classification=kind,classification_reason='Current native scan and canonical model adapter',
                selected_capability_id='mapped.fan_incidence_2d.v1' if kind=='MAPPED_PROXY' else None,
                candidate_parameter_ids=ids,confidence=1)))
    resolved=ResolvedTaskObject(task=intent,variables=variables,mappings=mappings,executable=True,capability_registry_version=reg.version)
    target=reg.metrics[intent.objective.metric_key]
    if target.unit=='K':
        unit=profile['signature'].get('native_temperature_unit',{})
        if unit.get('unit_name')!='K' or unit.get('scale_factor')!=1 or unit.get('offset')!=0:
            raise ValueError('CURRENT_NATIVE_KELVIN_UNIT_REQUIRED')
    return resolved,reg


def compile_plan(broker, task, session, snapshot_id, plan_object, *, recorded=None, version_id=None, identifier=None, publish=True, expected_contract=None):
    broker.controller.app.state.reviews.require(task,'mapping')
    plan=PlanObject.model_validate(plan_object);c=broker.controller
    diagnostic=diagnostic_request(plan.bindings)
    grid=fixed_grid.request(plan.model_dump())
    # Preserve the byte-compatible native tool envelope. The reviewed binding
    # carries the refinement-only effective deadline and enters the plan hash.
    seconds=grid['wall_budget_seconds'] if fixed_grid.has_extended_budget(grid) or fixed_grid.is_sweep(grid) else plan.seconds
    if diagnostic and (plan.mode!='fixed_points' or plan.verify_best or not plan.points or len(plan.points)!=1 or plan.proposal.get('termination',{}).get('max_trials')!=1):
        raise ValueError('DIAGNOSTIC_REQUIRES_SINGLE_FIXED_TARGET_WITHOUT_OPTIMIZATION')
    approved=c.app.state.reviews.require(task,'mapping')['draft']['payload']['content']
    if mapping_contract(plan_object)!=mapping_contract(approved['plan_object']):
        raise ValueError('APPROVED_MAPPING_CHANGED_REPUBLISH_MAPPING')
    snapshot,path=recorded if recorded else current_snapshot(c,task,session,snapshot_id)
    profile=snapshot['profile'];reg=registry(profile)
    if plan.mode=='optimization' and not plan.verify_best:raise ValueError('OPTIMIZATION_REQUIRES_BUDGETED_INDEPENDENT_VERIFICATION')
    intent=SimulationTaskObject.model_validate(plan.proposal)
    if plan.temperature_history_scope=='full' and intent.solver_requirements.iteration_extension_policy is not None:
        raise ValueError('FULL_TEMPERATURE_HISTORY_REQUIRES_FIXED_ITERATIONS')
    if (not intent.solver_requirements.residual_thresholds or intent.needs_information
            or intent.termination.max_wall_time_seconds is None or intent.termination.max_wall_time_seconds>seconds):
        raise ValueError('COMPLETE_NUMERICAL_CONTRACT_AND_FINITE_BUDGET_REQUIRED')
    resolved,reg=resolve_mapping(intent,plan.bindings,profile)
    resources=c.resources(task);preset=preset_for(c.root,resources)
    if (grid or diagnostic and diagnostic['solver_changes']) and not preset:raise ValueError('QUALIFIED_NUMERICAL_REFERENCE_REQUIRED')
    # A matched scientific reference preserves its validated solver/Gate contract.
    if preset:
        expected=preset['spec']['solver'];actual=intent.solver_requirements.model_dump(mode='json')
        if diagnostic or grid:expected=reference_solver(expected,actual,diagnostic or grid)
        validate_preset_solver(expected,actual,bounded_diagnostic=DIAGNOSTIC_KEY in plan.bindings)
        numerical=preset['spec']['optimization']
        if (actual['mass_balance_required']!=numerical['enable_legacy_mass_balance']
                or actual['mass_balance_relative_tolerance']!=numerical['mass_balance_relative_tolerance']):
            raise ValueError('SCIENTIFIC_PRESET_MASS_GATE_CHANGED')
        guard=actual.get('thermal_guard');old=expected.get('thermal_guard')
        if diagnostic and not diagnostic['solver_changes'] and old and guard and old.get('pseudo_courant')==1.0 and guard.get('pseudo_courant')==0.5:
            old={**old,'pseudo_courant':0.5}
        if old and (not guard or guard!={**old,'data_file':'paired-case-data'}):
            raise ValueError('SCIENTIFIC_PRESET_THERMAL_GATE_CHANGED')
        if grid:
            fixed_grid.require_identity(preset['spec']['connection']['baseline_sha256'],guard['data_sha256'])
            objective=intent.objective
            if (actual.get('iteration_extension_policy')!=expected.get('iteration_extension_policy')
                    or actual['iterations']!=expected['iterations']
                    or objective.metric_key!='volume-solid-heater-temperature-max-0cd0ed0c53'
                    or (objective.direction,objective.aggregation,objective.location,objective.unit)!=('minimize','volume-max','solid_heater','K')
                    or intent.constraints or plan.temperature_history_scope!='window'
                    or any(v.initial_value!=0 or v.minimum!=-45 or v.maximum!=45 for v in intent.variables)):
                raise ValueError('FIXED_GRID_SCIENTIFIC_CONTRACT_CHANGED')
            fields=type(intent.solver_requirements).model_fields
            if any(actual[key]!=field.default for key,field in fields.items() if key.startswith('verification_')):
                raise ValueError('FIXED_GRID_VERIFICATION_TOLERANCE_CHANGED')
    capture_request=diagnostic['capture'] if diagnostic else None
    if grid:
        report_names=[*guard['temperature_reports'],guard['heat_net_report'],guard['mass_in_report'],guard['mass_out_report']]
        capture_request={'reports':report_names,'required_metrics':report_names}
    evaluations=intent.termination.max_trials+int(plan.verify_best)
    template={'connection':{'job_endpoint':broker._worker_endpoint(),
        'connect_kwargs':{'precision':'double','processor_count':2,'ui_mode':'no_gui','cleanup_on_exit':True,'start_timeout':180},
        'solve_timeout_seconds':seconds,'connect_timeout_seconds':240,'client_timeout_seconds':60,'tool_timeout_seconds':120},
        # This is a shared campaign budget, not an equal per-point allocation.
        # The controller/Worker clamp each Job to the actual remaining deadline.
        'optimization':{'max_attempts_per_trial':1,'trial_timeout_seconds':plan.seconds if fixed_grid.is_sweep(grid) else seconds,'heartbeat_seconds':2}}
    endpoint='http://127.0.0.1:1/mcp' if recorded else native_for(c,task,session).require(task,session).endpoint
    experiment=compile_resolved_experiment(template,profile,resolved,reg,endpoint,task_id=task)
    def bind(spec):
        if preset:
            from dsh_fluent.spec import ExperimentSpec
            raw=spec.to_dict()
            reports={r['name']:r for r in raw['reports']}
            for report in preset['spec']['reports']:
                if report['name'] in reports and reports[report['name']]!=report:
                    # Parse defaults through the same Spec contract before comparing.
                    old_report=next(r for r in ExperimentSpec.from_dict(preset['spec']).reports if r.name==report['name'])
                    current_report=next(r for r in spec.reports if r.name==report['name'])
                    if old_report!=replace(current_report,unit=old_report.unit,flux_component=old_report.flux_component,locations=tuple(sorted(current_report.locations))):raise ValueError('SCIENTIFIC_REPORT_DEFINITION_CHANGED:'+report['name']+':'+str({k:(v,asdict(current_report)[k]) for k,v in asdict(old_report).items() if v!=asdict(current_report)[k]}))
                reports[report['name']]=report
            raw['reports']=list(reports.values())
            reference=ExperimentSpec.from_dict(preset['spec']).to_dict()['optimization']
            for key in ('enable_legacy_mass_balance','mass_flow_in_report','mass_flow_out_report',
                        'mass_balance_relative_tolerance','mass_balance_epsilon','native_mass_balance_report',
                        'conservation_checks','numerical_monitors'):
                raw['optimization'][key]=reference.get(key)
            spec=ExperimentSpec.from_dict(raw)
        return replace(spec,connection=replace(spec.connection,reuse_existing_session=True),
            execution_contract={**spec.execution_contract,**({'temperature_history_scope':'full','temperature_sampling':{'before_window_interval':5,'gate_window_interval':1,'interpolation':False}} if plan.temperature_history_scope=='full' else {}),'execution_context_mode':'FRESH_CONTROLLED',
                **({'diagnostic_request':diagnostic or {'solver_changes':grid['solver_changes']},'diagnostic_task_id':task} if diagnostic or grid else {}),
                **({'diagnostic_capture':capture_request} if capture_request else {}),
                **({'fixed_grid':grid} if grid else {}),
                'compute_budget':{'evaluations':evaluations,'seconds':seconds},'prior_mode':'NONE'})
    experiment=replace(experiment,semantic_spec=bind(experiment.semantic_spec),native_spec=bind(experiment.native_spec))
    if diagnostic or grid:
        from dsh_fluent.diagnostic_capture import validate_contract,resolve_profile
        capture, capture_path=resolve_profile(c.root,capture_request,experiment.native_spec)
        if capture:
            def with_capture(spec):return replace(spec,execution_contract={**spec.execution_contract,'diagnostic_capture':capture})
            experiment=replace(experiment,native_spec=with_capture(experiment.native_spec),semantic_spec=with_capture(experiment.semantic_spec))
        validate_contract(experiment.native_spec)
    def evidence(*unused):
        if recorded:
            item,path_now=recorded
            # Recorded evidence may qualify a review, never a running session.
            broker.versions.validate_recorded(task,item,path_now)
        else:item,_=current_snapshot(c,task,session,snapshot_id)
        if preset and sha(preset['path'])!=preset['sha256']:raise ValueError('SCIENTIFIC_PRESET_CHANGED')
        if diagnostic and capture_path and sha(capture_path)!=capture['native_profile_sha256']:raise ValueError('NATIVE_CAPTURE_PROFILE_CHANGED')
        return {'mapping':str(path),'objective':str(path),'numerics':item['raw_path'],**({'scientific_preset':preset['path']} if preset else {}),**({'native_capture_profile':str(capture_path)} if diagnostic and capture_path else {})}
    # Preset files are trusted configuration outside the experiment output tree.
    checked=None
    if plan.mode=='fixed_points':
        points=plan.points or [{v.id:v.initial_value for v in intent.variables}]
        reused=fixed_grid.reuse_count(grid)
        if len(points)-reused!=intent.termination.max_trials:raise ValueError('POINT_COUNT_MUST_MATCH_PLAN_TRIAL_BUDGET')
        checked=broker.checked_points(experiment,points,diagnostic=diagnostic)
        if reused:
            from .fixed_grid_reuse import qualify
            qualify(broker,experiment,grid,checked)
    elif plan.points is not None:raise ValueError('OPTIMIZATION_USES_THE_EXISTING_OPTUNA_SAMPLER')
    result=broker.stage_qualified(task,experiment,reg,independent_admission=evidence,verification=plan.verify_best,recorded=bool(recorded))
    if checked:
        result['payload']['fixed_points']=checked
        if diagnostic:result['payload']['diagnostic_target']={'native_initial':experiment.semantic_spec.design_points[0].values,'target':checked[0]['parameters'],'request':diagnostic}
        result['execution_kind']='FIXED_POINTS'
        result['sha256']=digest(result['payload'])
    result['snapshot_id']=snapshot_id
    result['plan_object']=plan.model_dump(mode='json')
    if version_id:result['execution_version_id']=version_id
    if version_id:result['seconds']=seconds
    if recorded:result['recorded_evidence_only']=True
    if expected_contract is not None and broker.scientific_contract(broker.public_plan(result))!=expected_contract:
        raise ValueError('EXECUTION_VERSION_COMPILED_CONTRACT_CHANGED')
    if identifier:
        previous=result['id'];result['id']=identifier
        broker.plans[identifier]=broker.plans.pop(previous)
        broker.admissions[identifier]=broker.admissions.pop(previous)
    broker._persist_plan(result,reg)
    if publish:broker.prepare(task,result['id'],seconds,recorded_only=bool(recorded))
    return broker.public_plan(result)
