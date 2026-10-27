"""Full native-module/Platform contracts with offline objects; never Fluent PASS."""
import copy,contextlib,io,json
from types import SimpleNamespace as NS
import pytest
from test_m3_report_fidelity import owned,identity
from test_m3_native_tagging import fixture as adapter_fixture
from dsh_simulation_agent.capability_unlock import native
from dsh_simulation_agent.capability_unlock.resources import BeforeMutationError
from dsh_simulation_agent.capability_unlock.research_session import native_input




@pytest.fixture
def native_setup(owned,monkeypatch,tmp_path):
    a,_,_,_=adapter_fixture(tmp_path);model=copy.deepcopy(a['model_state'])
    # Existing fixture uses different names; bind this exact approved pair.
    g=model['model_setup']['injection'][0];g['injection_thread']='wall-liner';g['extraction_thread']='wall-liner-cold'
    setup={'boundary_conditions':{'perforated_wall':model}}
    state={'valid':False,'calls':[],'close':0,'fail':False,'main':0,'drift':False,'counter_after':None,'setup':setup}
    class Command:
        def is_active(self):return True
        def __call__(self):
            state['calls'].append('initialize')
            if state['fail']:raise RuntimeError('OFFLINE_FAILURE_AFTER_DISPATCH')
            state['valid']=True
            if state['counter_after'] is not None:state['main']=state['counter_after']
            if state['drift']:setup['unauthorized']='CHANGED'
    active=NS(is_active=lambda:True,get_state=lambda:{})
    init=NS(get_state=lambda:{'method':'hybrid','iterations':10},standard_initialize=Command(),hybrid_initialize=Command(),
        hybrid_init_options=NS(general_settings=NS(iter_count=NS(get_state=lambda:10))))
    def rp_var(name):
        assert name=='number-of-iterations'
        return state['main']
    solver=NS(settings=NS(setup=NS(get_state=lambda:copy.deepcopy(setup)),
        solution=NS(initialization=init,report_definitions=NS(get_state=lambda:{}),methods=active,controls=active,
                    monitor=NS(residual=active))),
        fields=NS(field_data=NS(is_data_valid=lambda:state['valid'])),rp_vars=rp_var)
    async def call(endpoint,op,args,**kw):
        if op=='session_status':return identity()
        out=io.StringIO()
        try:
            with contextlib.redirect_stdout(out):exec(compile(args['code'],'OFFLINE_INIT_NATIVE_MODULE','exec'),{'solver':solver})
        except Exception as e:return {'status':'error','message':str(e),'stdout':out.getvalue()}
        return {'status':'ok','stdout':out.getvalue()}
    monkeypatch.setattr(native,'call',call)
    monkeypatch.setattr(owned,'close',lambda:state.update(close=state['close']+1))
    owned.gateway.generation=['fixture-epoch',1,1]
    case=tmp_path/'case';case.write_bytes(b'OFFLINE_ONLY')
    text=tmp_path/'input.txt';text.write_text(native_input(model),encoding='ascii')
    resources={'case':case,'input':text}
    diag=owned.initialization_diagnose(resources=resources,code_identity='c'*64)
    spec={**diag['contract_fields'],'method':'hybrid','max_internal_iterations':10}
    return owned,resources,state,spec

def test_full_native_probe_initializes_once_without_main_iteration_or_qualification(native_setup):
    item,resources,state,spec=native_setup
    r=item.initialization_probe(resources=resources,code_identity='c'*64,contract=spec)
    assert state['calls']==['initialize'] and not state['close']
    assert r['status']=='INITIALIZED_NOT_QUALIFIED' and r['main_solver_iterations']==0
    assert not r['native_marking_qualified'] and not r['cfd_result_valid']
    assert r['receipt_sha256']==native.sha(r['receipt_path'])

@pytest.mark.parametrize('after',[0,400])
def test_case_metadata_400_is_not_claimed_as_current_session_solved_steps(native_setup,after):
    item,resources,state,spec=native_setup
    state['main']=400;state['counter_after']=after
    diag=item.initialization_diagnose(resources=resources,code_identity='c'*64)
    spec.update(diag['contract_fields'])
    result=item.initialization_probe(resources=resources,code_identity='c'*64,contract=spec)
    assert result['case_iteration_metadata_before']==400 and result['case_iteration_metadata_after']==after
    assert result['main_solver_iterations']==0 and 'Not inferred from Case' in result['main_solver_iterations_evidence']

def test_counter_increase_after_initializer_is_uncertain(native_setup):
    item,resources,state,spec=native_setup;state['counter_after']=1
    with pytest.raises(ValueError,match='POSTCONDITION_UNCERTAIN'):
        item.initialization_probe(resources=resources,code_identity='c'*64,contract=spec)
    assert state['close']==1

@pytest.mark.parametrize('mutation',['source','code','generation','native_state','internal_budget','already_valid','counter_unknown','resource'])
def test_probe_rejects_preflight_drift_without_initialization(native_setup,mutation):
    item,resources,state,spec=native_setup;code='c'*64
    if mutation=='source':spec['source_receipt_sha256']='f'*64
    if mutation=='code':code='d'*64
    if mutation=='generation':spec['generation'][1]=2
    if mutation=='native_state':spec['holes_sha256']='f'*64
    if mutation=='internal_budget':spec['max_internal_iterations']=1
    if mutation=='already_valid':state['valid']=True
    if mutation=='counter_unknown':state['main']=None
    if mutation=='resource':resources['case'].write_bytes(b'CHANGED_OFFLINE')
    with pytest.raises(BeforeMutationError):item.initialization_probe(resources=resources,code_identity=code,contract=spec)
    assert not state['calls'] and not state['close']

@pytest.mark.parametrize('failure',['native','postcondition'])
def test_after_dispatch_failure_closes_owned_session_and_is_not_safe_rejection(native_setup,failure):
    item,resources,state,spec=native_setup
    state['fail']=failure=='native';state['drift']=failure=='postcondition'
    with pytest.raises(Exception) as exc:item.initialization_probe(resources=resources,code_identity='c'*64,contract=spec)
    assert not isinstance(exc.value,BeforeMutationError)
    assert state['calls']==['initialize'] and state['close']==1


@pytest.fixture
def thermal_setup(native_setup):
    item,resources,state,spec=native_setup
    # Actual disabled perforated-wall shape read from the 100W Case. There is
    # no hole count, discrete geometry, or bound perforated-wall input file.
    state['setup']['boundary_conditions']['perforated_wall']={
        'setup_method':'None','model_setup':{'ninjections':1,'urf':1,'injection':[
            {'injection_thread':False,'coupled':True,'extraction_thread':False,
             'uniform':'Uniform','static':'Dynamic','formulation':'Incompressible',
             'dynamic_setup':{'method':''}}]}}
    resources.pop('input')
    diag=item.initialization_diagnose(resources=resources,code_identity='c'*64)
    spec.update(diag['contract_fields'])
    return item,resources,state,spec


@pytest.mark.parametrize('method',['standard','hybrid'])
def test_disabled_perforated_wall_initializes_without_hole_config_or_input(thermal_setup,method):
    item,resources,state,spec=thermal_setup;spec['method']=method
    result=item.initialization_probe(resources=resources,code_identity='c'*64,contract=spec)
    assert state['calls']==['initialize'] and not state['close']
    assert result['protected_state_unchanged'] and result['main_solver_iterations']==0
    assert not result['cfd_result_valid'] and not result['native_marking_qualified']


@pytest.mark.parametrize('failure',['protected_state','resource','budget','already_valid'])
def test_disabled_perforated_wall_preserves_preflight_guards(thermal_setup,failure):
    item,resources,state,spec=thermal_setup
    if failure=='protected_state':state['setup']['changed_boundary']='DRIFT'
    if failure=='resource':resources['case'].write_bytes(b'CHANGED_OFFLINE')
    if failure=='budget':spec['max_internal_iterations']=1
    if failure=='already_valid':state['valid']=True
    with pytest.raises(BeforeMutationError):
        item.initialization_probe(resources=resources,code_identity='c'*64,contract=spec)
    assert not state['calls'] and not state['close']


def test_enabled_perforated_wall_still_requires_bound_input(native_setup):
    item,resources,state,spec=native_setup;resources.pop('input')
    diag=item.initialization_diagnose(resources=resources,code_identity='c'*64)
    spec.update(diag['contract_fields'])
    with pytest.raises(BeforeMutationError,match='BOUND_INPUT_REQUIRED'):
        item.initialization_probe(resources=resources,code_identity='c'*64,contract=spec)
    assert not state['calls']
