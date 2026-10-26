"""Full native-module/Platform contracts with offline objects; never Fluent PASS."""
import copy,contextlib,io,json
from types import SimpleNamespace as NS
import pytest
from test_m3_report_fidelity import owned,identity
from test_m3_report_platform_contract import platform,prepare,invoke,approve
from test_m3_native_tagging import fixture as adapter_fixture
from dsh_simulation_agent.capability_unlock import native
from dsh_simulation_agent.capability_unlock.authorization import OPERATIONS,validate_initialization_contract,BeforeMutationError
from dsh_simulation_agent.capability_unlock.research_session import native_input

def contract():
    return {'initialization_probe':{'method':'hybrid','max_internal_iterations':10,
        'generation':['fixture-epoch',1,1],**{k:'a'*64 for k in ['source_receipt_sha256',
        'holes_sha256','protected_state_sha256','initialization_state_sha256']}},
        'operation_limits':{'initialization_probe':1}}

@pytest.mark.parametrize('mutation',['level','combined_operations','operations_budget','seconds','iterations',
 'domain','extra_contract','limit','method','internal','bool_internal','receipt','generation','unknown_hash','extra_parameter'])
def test_contract_cannot_expand_initialization_scope(mutation):
    c=contract();level='D';ops=['initialization_probe'];b=dict(operations=1,seconds=600,iterations=0);d={}
    if mutation=='level':level='RD'
    if mutation=='combined_operations':ops.append('development')
    if mutation=='operations_budget':b['operations']=2
    if mutation=='seconds':b['seconds']=601
    if mutation=='iterations':b['iterations']=1
    if mutation=='domain':d={'x':[0,1]}
    if mutation=='extra_contract':c['code']='arbitrary'
    if mutation=='limit':c['operation_limits']['initialization_probe']=2
    if mutation=='method':c['initialization_probe']['method']='patch'
    if mutation=='internal':c['initialization_probe']['max_internal_iterations']=21
    if mutation=='bool_internal':c['initialization_probe']['max_internal_iterations']=True
    if mutation=='receipt':c['initialization_probe']['source_receipt_sha256']=''
    if mutation=='generation':c['initialization_probe']['generation']=['wrong-shape']
    if mutation=='unknown_hash':c['initialization_probe']['holes_sha256']='UNKNOWN'
    if mutation=='extra_parameter':c['initialization_probe']['python']='arbitrary'
    with pytest.raises(ValueError):validate_initialization_contract(level,ops,b,d,c)

def test_d_only_contract_and_rd_exclusion():
    validate_initialization_contract('D',['initialization_probe'],dict(operations=1,seconds=600,iterations=0),{},contract())
    assert 'initialization_probe' in OPERATIONS['D'] and 'initialization_probe' not in OPERATIONS['RD']|OPERATIONS['R']|OPERATIONS['E']

@pytest.fixture
def native_setup(owned,monkeypatch,tmp_path):
    a,_,_,_=adapter_fixture(tmp_path);model=copy.deepcopy(a['model_state'])
    # Existing fixture uses different names; bind this exact approved pair.
    g=model['model_setup']['injection'][0];g['injection_thread']='wall-liner';g['extraction_thread']='wall-liner-cold'
    setup={'boundary_conditions':{'perforated_wall':model}}
    state={'valid':False,'calls':[],'close':0,'fail':False,'main':0,'drift':False,'counter_after':None}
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

def test_platform_approval_idempotency_and_single_operation_limit(platform,monkeypatch):
    app,task,c=platform;calls=[]
    monkeypatch.setattr(c.native,'initialization_probe',lambda **kw:calls.append(kw) or {'status':'INITIALIZED_NOT_QUALIFIED'})
    g=prepare(c,task,['initialization_probe'],budget=1,level='D',contract=contract());args={'grant':g['id']}
    assert not invoke(app,task,'fluent_initialization_probe',args)['ok'] and not calls
    approve(c,task,g)
    assert not invoke(app,task,'fluent_initialization_probe',{**args,'method':'arbitrary'})['ok']
    assert not invoke(app,task,'fluent_initialization_probe',args,session='OTHER')['ok']
    assert invoke(app,task,'fluent_initialization_probe',args)['ok'] and len(calls)==1
    assert invoke(app,task,'fluent_initialization_probe',args)['ok'] and len(calls)==1
    assert not invoke(app,task,'fluent_initialization_probe',args,key='second')['ok'] and len(calls)==1

def test_uncertain_probe_cannot_replay_with_same_or_new_key(platform,monkeypatch):
    app,task,c=platform;calls=[]
    def fail(**kw):calls.append(1);raise RuntimeError('OFFLINE_AFTER_DISPATCH')
    monkeypatch.setattr(c.native,'initialization_probe',fail)
    g=prepare(c,task,['initialization_probe'],budget=1,level='D',contract=contract());approve(c,task,g)
    args={'grant':g['id']}
    for key in ['one','one','second']:
        assert not invoke(app,task,'fluent_initialization_probe',args,key=key)['ok']
    assert len(calls)==1
    with c.grants.db() as db:assert db.execute('select state from operations').fetchone()[0]=='UNCERTAIN'

@pytest.mark.parametrize('level,ops',[('R',['research']),('RD',['inspect']),('D',['development']),('E',['trial'])])
def test_other_operations_never_dispatch_initialization(platform,monkeypatch,level,ops):
    app,task,c=platform
    monkeypatch.setattr(c.native,'initialization_probe',lambda **kw:pytest.fail('scope bypass'))
    extra={k:{} for k in ('case','data','mapping','objective','gate','solver','reviews','verification')} if level=='E' else None
    g=prepare(c,task,ops,level=level,contract=extra);approve(c,task,g)
    assert not invoke(app,task,'fluent_initialization_probe',{'grant':g['id']})['ok']

def test_adapter_mediation_cannot_smuggle_initialization(platform,monkeypatch):
    import dsh_simulation_agent.capability_unlock.tools as tools
    app,task,c=platform
    checkout=c.root.parent/'dev'/task['id'];project=checkout/'offline-adapter';project.mkdir(parents=True)
    (project/'adapter.py').write_text('# OFFLINE NOT EXECUTED\n')
    monkeypatch.setattr(c.native,'initialization_probe',lambda **kw:pytest.fail('adapter bypass'))
    def run(runtime,workspace,evidence,source,payload,mediate):
        return mediate({'operation':'fluent_initialization_probe','arguments':{}},'OFFLINE_ADAPTER_SHA')
    monkeypatch.setattr(tools,'run_adapter',run)
    g=prepare(c,task,['adapter_test'],level='D');approve(c,task,g)
    r=invoke(app,task,'fluent_adapter_test',{'grant':g['id'],'project':'offline-adapter','payload':{}})
    assert not r['ok'] and 'ADAPTER_OPERATION_NOT_REGISTERED' in r['error']['message']
