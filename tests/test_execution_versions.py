"""Execution revision fault contracts. Provider/Fluent boundaries are OFFLINE ONLY."""
import asyncio,copy,json,time
from pathlib import Path
from types import SimpleNamespace as NS
from uuid import uuid4
import pytest
from test_universal_execution import thermal
from test_development_upload import dev,upload,create,HDF
from offline_scientific_reviews import fixture_reviews,human_accept
from dsh_simulation_agent.capability_unlock.resources import sha
from dsh_simulation_agent.capability_unlock.model_execution import collect_snapshot
from dsh_simulation_agent.capability_unlock.execution import ExecutionBroker


def revision(plan):
    p=copy.deepcopy(plan);p.update(seconds=1800,verify_best=False,points=[{'theta_plus':0.0,'theta_minus':0.0}],temperature_history_scope='full')
    p['proposal']['termination'].update(max_trials=1,max_wall_time_seconds=1800)
    p['proposal']['solver_requirements'].update(iterations=2500,iteration_extension_policy=None)
    return p


def freeze_rows(store):
    with store.db() as db:
        return [tuple(r) for table in ('ui_drafts','ui_reviews') for r in db.execute('SELECT * FROM '+table+' ORDER BY rowid')]


@pytest.fixture
def version_base(thermal):
    broker,snapshot,plan,_,_=thermal;c=broker.controller
    old=broker.compile('task','session',snapshot['snapshot_id'],plan)
    human_accept(c.app.state.reviews,'task','execution')
    broker.runs[old['id']]={'task':'task','session':'session','plan':old['id'],'status':'FINISHED','review_id':c.app.state.reviews.current('task')['stages']['execution']['review']['id'],'output':str(c.workspace/'old-campaign')}
    broker._save()
    return broker,snapshot,plan,old


def test_solver_free_compilation_fresh_review_exact_repeat_and_restart(version_base,monkeypatch):
    broker,snapshot,plan,old=version_base;c=broker.controller
    prior=freeze_rows(c.app.state.store);old_file=c.workspace/'execution-plan-records'/(old['id']+'.json');old_hash=sha(old_file)
    monkeypatch.setattr(c.native,'require',lambda *a:pytest.fail('Fluent must not be contacted before approval'))
    base=c.app.state.reviews.current('task')['stages']['execution']['draft']['sha'];request=uuid4().hex
    result,created=broker.versions.create('task',request,base,revision(plan))
    assert created;v=result['current_execution_version'];assert v['status']=='AWAITING_REVIEW'
    assert v['plan_id']!=old['id'] and v['execution_sha']!=base
    assert all(r in freeze_rows(c.app.state.store) for r in prior) and sha(old_file)==old_hash
    assert all(c.app.state.reviews.current('task')['stages'][s]['status']=='REVIEWED' for s in ('prior','mapping'))
    assert c.app.state.reviews.current('task')['stages']['execution']['review'] is None
    again,created=broker.versions.create('task',request,base,revision(plan));assert not created and again['current_execution_version']['version_id']==v['version_id']
    changed=revision(plan);changed['seconds']=1801
    with pytest.raises(ValueError,match='IDEMPOTENCY_CONFLICT'):broker.versions.create('task',request,base,changed)
    with pytest.raises(ValueError,match='EXECUTION_REVIEW_REQUIRED'):broker.start('task','session',v['plan_id'])
    restarted=ExecutionBroker(c);c.execution=restarted;restarted.restore_plan(v['plan_id'])
    restarted.recover_prepared() # No approval => no native startup.
    assert restarted.versions.projection('task')['current_execution_version']['status']=='AWAITING_REVIEW'
    assert len(restarted.runs)==1


@pytest.mark.parametrize('kind',['mapping','case','data','raw','busy','gate'])
def test_unsafe_revisions_cannot_compile_or_replace_old_review(version_base,kind):
    broker,snapshot,plan,old=version_base;c=broker.controller
    before=c.app.state.reviews.current('task')['stages']['execution']['draft']['sha'];p=revision(plan)
    if kind=='mapping':p['proposal']['variables'][0]['maximum']=40
    elif kind in ('case','data'):Path(c.resources('task')[kind]).write_bytes(b'CHANGED_OFFLINE_INPUT')
    elif kind=='raw':Path(json.loads(Path(snapshot['snapshot_path']).read_text(encoding='utf-8'))['raw_path']).write_text('CHANGED')
    elif kind=='busy':broker.runs[old['id']]['status']='RUNNING'
    elif kind=='gate':p['proposal']['solver_requirements']['thermal_guard']['temperature_span_K']=1.0
    with pytest.raises(ValueError):broker.versions.create('task',uuid4().hex,before,p)
    assert c.app.state.reviews.current('task')['stages']['execution']['draft']['sha']==before


def test_full_history_preserves_exact_iteration_work_and_original_last201_gate(capsys):
    from dsh_fluent.thermal_guard import solve_lines,evaluate_thermal_guard
    guard={'heat_net_report':'heat','mass_in_report':'in','mass_out_report':'out','temperature_reports':['max','avg'],
        'window':201,'heat_source_W':100.,'heat_relative_tolerance':.01,'mass_relative_tolerance':.001,'temperature_span_K':.1}
    count=2500
    def iterate(iter_count):
        nonlocal count
        assert iter_count in (1,4,5);count+=iter_count
    def compute(report_defs):
        # Initial large drift must remain visible without changing the original last-window Gate.
        return [{'heat':[0.,'W'],'in':[1.,'kg/s'],'out':[-1.,'kg/s'],'max':[330.+(5000-count)*.0001,'K'],'avg':[329.+(5000-count)*.0001,'K']}]
    env={'solver':NS(settings=NS(solution=NS(run_calculation=NS(iterate=iterate),report_definitions=NS(compute=compute))))}
    exec('\n'.join(solve_lines(guard,2500,record_full=True)),env)
    full=env['__vp_full_thermal_history_raw'];tail=env['__vp_thermal_history_raw'];assert len(full)==661 and count==5000
    offsets=env['__vp_temperature_iteration_offsets']
    assert offsets[:2]==[5,10] and offsets[-202:]==list(range(2299,2501))
    assert tail==full[-201:]
    thresholds={n:.001 for n in ['continuity','x-velocity','y-velocity','z-velocity','energy','k','omega']}
    stdout='\n'.join(str(i)+' '+' '.join(['1e-7']*7)+' 0:00:00 0' for i in range(2500,5001))
    result=evaluate_thermal_guard(guard,tail,stdout,thresholds)
    assert result['passed'] and result['samples']==201
    assert max(result['temperature_spans_K'].values())<.1
    assert len(capsys.readouterr().out.splitlines())==661


def test_native_tool_schema_is_byte_compatible_with_existing_sessions(tmp_path):
    from dsh_simulation_agent.capability_unlock.tools import UnlockTools
    from dsh_simulation_agent.ui_v05.domain import fingerprint
    tools=UnlockTools(NS(workspace=tmp_path,scans={}),NS(app=None))
    assert fingerprint(tools.schemas())=='dcaec96bb2974d16b9f4f0579055ce3170acd0cea3f1403d473a4c943bc4ff7b'


@pytest.mark.parametrize('bad_offset',[False,True])
def test_runner_keeps_sparse_native_indices_and_rejects_fabricated_offsets(thermal,tmp_path,monkeypatch,bad_offset):
    from dsh_fluent.runner import FluentExperimentRunner,FluentExperimentError
    broker,scan,plan,_,_=thermal
    compiled=broker.compile('task','session',scan['snapshot_id'],revision(plan));_,experiment,registry=broker.plans[compiled['id']]
    spec=experiment.native_spec;guard=spec.solver.thermal_guard
    offsets=list(range(5,2299,5))+[2299]+list(range(2300,2501))
    raw=[[{guard['heat_net_report']:[0.,'W'],guard['mass_in_report']:[1.,'kg/s'],guard['mass_out_report']:[-1.,'kg/s'],
        guard['temperature_reports'][0]:[330.-x*.00001,'K'],guard['temperature_reports'][1]:[329.-x*.00001,'K']}] for x in offsets]
    parameters=spec.design_points[0].values
    reports={r.name:[329.975 if r.unit=='K' else 0.,r.unit] for r in spec.reports}
    payload={'parameters':parameters,'computed_reports':reports,'thermal_history_raw':raw[-201:],
        'temperature_history_raw':raw,'temperature_iteration_offsets':offsets,
        'execution_context_load_ack':{'state':'VALID','case_load_acknowledged':True,'case_sha256':spec.connection.baseline_sha256,
            'data_load_acknowledged':True,'data_sha256':guard['data_sha256']}}
    if bad_offset:payload['temperature_iteration_offsets']=offsets[:-1]+[2499]
    header='iter continuity x-velocity y-velocity z-velocity energy k omega time/iter'
    stdout=header+'\n'+'\n'.join(str(i)+' '+' '.join(['1e-7']*7)+' 0:00:00 '+str(5 if i==2500 else 0) for i in range(2500,5001))
    stdout+='\nVEGAPUNK_FLUENT_RESULT='+repr(payload)
    runner=FluentExperimentRunner(spec,tmp_path/'runner',execution_context=(experiment,registry));runner._client=object()
    runner._session_observation=NS(fluent_session_id='OFFLINE',identity_status='OFFLINE',mcp_server_epoch_id='OFFLINE',connection_generation=1)
    async def checked(*a,**kw):pass
    async def execute(*a,**kw):return {'stdout':stdout}
    monkeypatch.setattr(runner,'_check_session',checked);monkeypatch.setattr(runner,'_validated_run_code',execute)
    if bad_offset:
        with pytest.raises(FluentExperimentError,match='offsets'):asyncio.run(runner.evaluate_point(parameters,name='OFFLINE'))
    else:
        result=asyncio.run(runner.evaluate_point(parameters,name='OFFLINE'))
        assert result['iterations_actual']==2500 and len(result['temperature_history'])==661
        assert result['temperature_history'][0]['iteration']==2505 and result['temperature_history'][-1]['iteration']==5000
        assert [x['iteration'] for x in result['temperature_history'][-201:]]==list(range(4800,5001))
        assert result['thermal_guard']['samples']==201 and result['thermal_guard']['passed']


def test_pinned_scan_from_previous_web_instance_compiles_without_contacting_fluent(thermal,monkeypatch):
    broker,oldscan,plan,_,signature=thermal;c=broker.controller
    previous=c.root/'evidence/ui-v05/previous-instance';previous.mkdir(parents=True);c.evidence=previous
    def host(code):
        p=previous/'native-host.json';p.write_text(json.dumps({'code':code,'value':signature}))
        return {'value':copy.deepcopy(signature),'evidence':str(p),'sha256':sha(p)}
    monkeypatch.setattr(c.native,'host',host)
    scan=collect_snapshot(c.native,resources=c.resources('task'),code_identity=c.code_identity())
    old=broker.compile('task','session',scan['snapshot_id'],plan)
    human_accept(c.app.state.reviews,'task','execution')
    current=c.root/'evidence/ui-v05/new-instance';current.mkdir();c.evidence=current
    monkeypatch.setattr(c.native,'require',lambda *a:pytest.fail('recorded compilation must not start Fluent'))
    base=c.app.state.reviews.current('task')['stages']['execution']['draft']['sha']
    result,_=broker.versions.create('task',uuid4().hex,base,revision(plan))
    assert result['current_execution_version']['status']=='AWAITING_REVIEW'
    with pytest.raises(ValueError):broker.versions.evidence_path(c.root.parent/'outside.json')


def test_response_loss_after_draft_publish_recovers_one_version(version_base,monkeypatch):
    broker,_,plan,_=version_base;c=broker.controller
    base=c.app.state.reviews.current('task')['stages']['execution']['draft']['sha'];request=uuid4().hex
    original=broker.versions._save
    monkeypatch.setattr(broker.versions,'_save',lambda row:(_ for _ in ()).throw(OSError('OFFLINE lost final receipt')))
    with pytest.raises(OSError):broker.versions.create('task',request,base,revision(plan))
    visible=broker.versions.projection('task')['current_execution_version'];assert visible['execution_sha']
    restored=ExecutionBroker(c);c.execution=restored
    monkeypatch.setattr(restored,'_worker_endpoint',lambda:'http://127.0.0.1:18839/mcp')
    result,_=restored.versions.create('task',request,base,revision(plan))
    assert result['current_execution_version']['execution_sha']==visible['execution_sha']
    assert result['current_execution_version']['version_id']==visible['version_id']
    with c.app.state.store.db() as db:
        assert db.execute("SELECT COUNT(*) FROM ui_drafts WHERE task_id='task' AND stage='execution'").fetchone()[0]==2


def test_pending_version_can_refresh_qualified_platform_code_without_new_scientific_review(version_base,monkeypatch):
    broker,_,plan,_=version_base;c=broker.controller
    base=c.app.state.reviews.current('task')['stages']['execution']['draft']['sha'];rid=uuid4().hex
    v=broker.versions.create('task',rid,base,revision(plan))[0]['current_execution_version']
    monkeypatch.setattr(c,'code_identity',lambda:'OFFLINE_NEW_QUALIFIED_RELEASE')
    monkeypatch.setattr(c.native,'require',lambda *a:pytest.fail('No solver before approval'))
    latest,created=broker.versions.create('task',rid,base,revision(plan))
    assert not created and latest['current_execution_version']['execution_sha']==v['execution_sha']
    assert broker.plans[v['plan_id']][0]['code']=='OFFLINE_NEW_QUALIFIED_RELEASE'


def test_scientific_contract_mismatch_never_replaces_review_bound_plan(version_base):
    from dsh_simulation_agent.capability_unlock.model_execution import compile_plan
    broker,_,plan,_=version_base;c=broker.controller
    base=c.app.state.reviews.current('task')['stages']['execution']['draft']['sha']
    v=broker.versions.create('task',uuid4().hex,base,revision(plan))[0]['current_execution_version'];row=broker.versions.get('task',v['version_id'])
    path=c.workspace/'execution-plan-records'/(v['plan_id']+'.json');before=sha(path)
    expected=copy.deepcopy(c.app.state.reviews.current('task')['stages']['execution']['draft']['payload']['content']['compiled_contract'])
    expected['budget']['iterations']=2499
    source=Path(row['snapshot_path']);item=json.loads(source.read_text(encoding='utf-8'))
    with pytest.raises(ValueError,match='COMPILED_CONTRACT_CHANGED'):
        compile_plan(broker,'task','session',row['snapshot_sha256'],row['plan_object'],recorded=(item,source),
            version_id=v['version_id'],identifier=v['plan_id'],expected_contract=expected)
    assert sha(path)==before and c.app.state.reviews.current('task')['stages']['execution']['draft']['sha']==v['execution_sha']


def test_new_execution_card_never_inherits_old_counts_constraints_or_blockers(version_base):
    broker,_,plan,_=version_base;c=broker.controller;reviews=c.app.state.reviews
    mapped=reviews.require('task','mapping');stale=copy.deepcopy(mapped['draft']['payload']['content'])
    stale.update(execution_parameters={'fixed_points':5,'iterations_per_fixed_point':1200,'total_budget_seconds':10800,'independent_best_recompute':1},
        constraints=['旧五点1200步'],uncertainties=['旧1200编译待确认'],blockers=['旧映射待审批'],scope='旧五点六次10800秒')
    reviews.publish('task','mapping',stale,mapped['draft']['payload']['evidence_event_ids'])
    base=reviews.current('task')['stages']['execution']['draft']['sha']
    broker.versions.create('task',uuid4().hex,base,revision(plan))
    state=reviews.current('task');content=state['stages']['execution']['draft']['payload']['content']
    assert content['execution_parameters']['fixed_points']==1 and content['execution_parameters']['iterations_per_fixed_point']==2500
    assert content['execution_parameters']['total_budget_seconds']==1800 and content['execution_parameters']['independent_best_recompute']==0
    assert '旧' not in ''.join(content['constraints']+content['uncertainties']+content['blockers'])
    assert '10800' not in content['scope'] and '1200' not in content['summary']
    assert state['stages']['mapping']['draft']['payload']['content']==stale
    assert state['stages']['mapping']['review']['id']==mapped['review']['id']


def test_pending_version_mechanically_blocks_native_solver_tools(api_version_base,monkeypatch):
    app,client,h,task,plan,old,review,native=api_version_base;c=app.state.capability;tid=task['id']
    c.execution.versions.create(tid,uuid4().hex,review['draft_sha'],revision(plan))
    monkeypatch.setattr(c,'connect_native',lambda *a,**kw:pytest.fail('Fluent cannot launch before new execution review'))
    for name,args in [('fluent_connect',{}),('simulation_scan',{}),('simulation_prepare',{})]:
        result=c.tools.call(name,args,task_id=tid,session_id=task['session_id'],call_id=uuid4().hex)
        assert not result['ok'] and result['error']['code']=='EXECUTION_VERSION_REVIEW_REQUIRED'


def test_approved_preflight_restart_preserves_deadline_and_executing_is_not_replayed(version_base,monkeypatch):
    broker,_,plan,_=version_base;c=broker.controller
    base=c.app.state.reviews.current('task')['stages']['execution']['draft']['sha']
    version=broker.versions.create('task',uuid4().hex,base,revision(plan))[0]['current_execution_version']
    human_accept(c.app.state.reviews,'task','execution')
    c.task_output=lambda task,pid:c.workspace/'outputs'/pid
    calls=[];monkeypatch.setattr(broker,'_launch',lambda *args:calls.append(args))
    broker.recover_prepared();assert len(calls)==1
    pid=version['plan_id'];deadline=broker.runs[pid]['deadline_utc']
    restored=ExecutionBroker(c);c.execution=restored
    resumed=[];monkeypatch.setattr(restored,'_launch',lambda *args:resumed.append(args))
    restored.recover_prepared();assert len(resumed)==1 and restored.runs[pid]['deadline_utc']==deadline
    restored.runs[pid]['phase']='EXECUTING';restored._save()
    final=ExecutionBroker(c);c.execution=final
    monkeypatch.setattr(final,'_launch',lambda *args:pytest.fail('reserved solve must never replay'))
    final.recover_prepared()


@pytest.fixture
def api_version_base(dev,thermal,monkeypatch):
    app,client,headers=dev;c=app.state.capability
    model=upload(client,headers).json()['model'];model=upload(client,headers,'data',model['model_id'],HDF+b'DATA').json()['model'];task=create(client,headers,model['model_id'])
    _,_,plan,reference,signature=thermal;plan=copy.deepcopy(plan);resources=c.resources(task['id'])
    plan['proposal']['solver_requirements']['thermal_guard']['data_sha256']=sha(resources['data'])
    reference=copy.deepcopy(reference);reference['connection']['baseline_sha256']=sha(resources['case']);reference['solver']['thermal_guard']['data_sha256']=sha(resources['data'])
    preset=c.evidence/'preset.json';preset.write_text(json.dumps({'spec':reference}))
    import dsh_simulation_agent.capability_unlock.model_execution as module
    monkeypatch.setattr(module,'preset_for',lambda *a:{'path':str(preset),'sha256':sha(preset),'spec':reference})
    native=c.native_for(task['id']);native.task,native.session=task['id'],task['session_id']
    gateway=NS(generation=('OFFLINE',1,1),owned_mutation=None,endpoint='http://127.0.0.1:1/mcp')
    monkeypatch.setattr(native,'require',lambda *a:gateway)
    def host(code):
        p=c.evidence/('scan-'+uuid4().hex+'.json');p.write_text(json.dumps({'code':code,'value':signature}))
        return {'value':copy.deepcopy(signature),'evidence':str(p),'sha256':sha(p)}
    monkeypatch.setattr(native,'host',host)
    monkeypatch.setattr(c.execution,'_worker_endpoint',lambda:'http://127.0.0.1:18839/mcp')
    reviews=app.state.reviews
    app.state.store.event(task['id'],'tool.result',{'ok':True});eid=app.state.store.events(task['id'])[-1]['id']
    for stage,content in [('prior',{'mode':'NONE'}),('mapping',{'plan_object':plan})]:
        reviews.publish(task['id'],stage,content,[eid]);human_accept(reviews,task['id'],stage)
    scan=collect_snapshot(native,resources=resources,code_identity=c.code_identity())
    old=c.execution.compile(task['id'],task['session_id'],scan['snapshot_id'],plan)
    decision=human_accept(reviews,task['id'],'execution')
    c.execution.runs[old['id']]={'task':task['id'],'session':task['session_id'],'plan':old['id'],'status':'FINISHED','review_id':decision['id'],'output':str(c.workspace/'OFFLINE-OLD')};c.execution._save()
    yield app,client,headers,task,plan,old,decision,native
    c.execution.runs.clear()


def test_real_routes_lost_response_historical_approval_dedup_and_new_third_approval(api_version_base,monkeypatch):
    app,client,h,task,plan,old,old_review,native=api_version_base;c=app.state.capability;tid=task['id'];root=f'/api/ui/tasks/{tid}'
    old_rows=freeze_rows(app.state.store);draft=app.state.reviews.current(tid)['stages']['execution']['draft']
    body={'request_id':uuid4().hex,'base_execution_sha':draft['sha'],'plan_object':revision(plan)}
    r=client.post(root+'/execution-versions',headers=h,json=body);assert r.status_code==201,r.text
    version=r.json()['version'];pid=version['plan_id']
    # First response may be lost. Retry/restart must return the same prepared version.
    repeated=client.post(root+'/execution-versions',headers=h,json=body);assert repeated.status_code==200 and repeated.json()['version']['version_id']==version['version_id']
    assert all(r in freeze_rows(app.state.store) for r in old_rows)
    replay=client.post(root+'/reviews/execution',headers=h,json={'request_id':old_review['id'],'draft_sha':old_review['draft_sha'],'decision':'accept','feedback':old_review['feedback']})
    assert replay.status_code==200 and replay.json()['duplicate'] and len(c.execution.runs)==1
    monitor=client.get(root+'/monitor',params={'execution_version':version['version_id']}).json()
    assert not monitor['jobs'] and not monitor['points']
    report=client.get(root+'/report').json();assert report['execution_version']==version['version_id'] and report['gate']['status']=='NOT_RUN'
    assert report['budget']['elapsed_seconds'] is None
    preflight=[];dispatched=[]
    def call(name,args,**kw):
        preflight.append(name)
        if name=='simulation_scan':
            scan=collect_snapshot(native,resources=c.resources(tid),code_identity=c.code_identity());return {'ok':True,'data':scan}
        return {'ok':True,'data':{}}
    monkeypatch.setattr(c.tools,'call',call)
    def dispatch(task_,session_,plan_,call_):
        checked,experiment,registry=c.execution._current(task_,plan_)
        assert not checked.get('recorded_evidence_only')
        assert experiment.native_spec.solver.iterations==2500 and checked['trial_limit']==1 and checked['verification_limit']==0
        assert c.execution.runs[plan_]['deadline_utc']<time.time()+1801
        dispatched.append(plan_);return {'summary':{'best_status':'OFFLINE_NO_SOLVE'}}
    monkeypatch.setattr(c.execution,'dispatch',dispatch)
    request={'request_id':uuid4().hex,'draft_sha':version['execution_sha'],'decision':'accept','feedback':'OFFLINE HUMAN ONLY'}
    accepted=client.post(root+'/reviews/execution',headers=h,json=request);assert accepted.status_code==200,accepted.text
    for _ in range(200):
        if c.execution.runs[pid]['status']!='RUNNING':break
        time.sleep(.05)
    assert c.execution.runs[pid]['status']=='FINISHED',c.execution.runs[pid]
    assert preflight==['fluent_connect','simulation_scan'] and dispatched==[pid]
    assert client.post(root+'/reviews/execution',headers=h,json=request).json()['duplicate']
    assert dispatched==[pid] and len(c.execution.runs)==2


def test_expired_auth_rejects_before_mutation_and_new_epoch_restores_same_versions(api_version_base,monkeypatch):
    app,c,h,task,plan,old,review,_=api_version_base;tid=task['id'];security=app.state.security
    body={'request_id':uuid4().hex,'base_execution_sha':review['draft_sha'],'plan_object':revision(plan)}
    security.epoch=uuid4().hex
    assert c.post(f'/api/ui/tasks/{tid}/execution-versions',headers=h,json=body).json()['code']=='LOCAL_AUTH_REQUIRED'
    assert not app.state.capability.execution.versions.projection(tid)['versions'][-1].get('request_id')
    from test_preview_security import ORIGIN
    # Original local launcher issues a short-lived same-owner ticket; no TTL/security weakening.
    with app.state.store.db() as db:owner=db.execute('SELECT owner_id FROM ui_task_owners WHERE task_id=?',(tid,)).fetchone()[0]
    ticket=security.issue(owner=owner)
    assert c.post('/api/ui/authorize',headers={'origin':ORIGIN},json={'ticket':ticket}).status_code==200
    bootstrap=c.get('/api/ui/bootstrap').json();headers={'origin':ORIGIN,'x-ui-human-control':bootstrap['human_control']}
    assert c.post(f'/api/ui/tasks/{tid}/execution-versions',headers=headers,json=body).status_code==201


def test_dispatch_remaining_deadline_uses_original_integer_runtime_contract(version_base,monkeypatch):
    """Real dispatch must reach the strict native boundary, not a stub dispatch."""
    from dsh_simulation_agent.capability_unlock.operations import Operations
    broker,_,plan,old=version_base;c=broker.controller
    c.operations=Operations(c.workspace)
    def output(task,pid):
        p=c.workspace/'outputs'/pid;p.mkdir(parents=True,exist_ok=True);return p
    c.task_output=output
    broker.runs[old['id']]['deadline_utc']=time.time()+1700.8
    calls=[];closed=[]
    def reserve(seconds):
        # Same unchanged input contract as OwnedNative.reserve_runtime.
        if type(seconds) is not int or not 1<=seconds<=14400:
            raise ValueError('BOUNDED_RUNTIME_SECONDS_REQUIRED')
        calls.append(seconds)
    c.native.reserve_runtime=reserve;c.native.close=lambda:closed.append(True)
    async def fixed(*a):return {'solved_points':0,'best_status':'OFFLINE_NO_SOLVE'}
    monkeypatch.setattr(broker,'_run_points',fixed)
    result=broker.dispatch('task','session',old['id'],'offline-fractional-budget')
    assert result['summary']['best_status']=='OFFLINE_NO_SOLVE'
    assert calls and 1698<=calls[0]<=1700 and closed==[True]
    assert broker.dispatch('task','session',old['id'],'offline-fractional-budget')==result
    assert len(calls)==1


def test_failed_before_job_report_retains_run_error_and_no_historical_results(api_version_base):
    app,client,h,task,plan,old,old_review,_=api_version_base;c=app.state.capability;tid=task['id']
    root=f'/api/ui/tasks/{tid}'
    r=client.post(root+'/execution-versions',headers=h,json={'request_id':uuid4().hex,
        'base_execution_sha':old_review['draft_sha'],'plan_object':revision(plan)})
    assert r.status_code==201
    v=r.json()['version']
    c.execution.runs[v['plan_id']]={'task':tid,'session':task['session_id'],'plan':v['plan_id'],
        'status':'FAILED_REQUIRES_REVIEW','phase':'EXECUTING','error':'BOUNDED_RUNTIME_SECONDS_REQUIRED',
        'execution_version_id':v['version_id'],'output':str(c.workspace/'offline-no-job')}
    result=client.get(root+'/report',params={'execution_version':v['version_id']}).json()
    assert result['completeness']['calculation']=='FAILED_BEFORE_JOB'
    assert result['budget']['reserved_jobs']==0 and result['budget']['elapsed_seconds'] is None
    assert result['gate']['status']=='NOT_RUN' and not result['monitor']['points']
    assert result['verification']['status']=='NOT_RUN'
    assert result['diagnostics']==[{'plan_id':v['plan_id'],'execution_version_id':v['version_id'],
        'status':'FAILED_REQUIRES_REVIEW','phase':'EXECUTING','error':'BOUNDED_RUNTIME_SECONDS_REQUIRED',
        'source':'persisted_execution_run','job_ids':[]}]


def test_dispatch_subsecond_budget_never_reserves_campaign_or_native_runtime(version_base):
    from dsh_simulation_agent.capability_unlock.operations import Operations
    broker,_,_,old=version_base;c=broker.controller;c.operations=Operations(c.workspace)
    parent=c.workspace/'outputs';parent.mkdir();c.task_output=lambda *a:parent
    broker.runs[old['id']]['deadline_utc']=time.time()+.5
    c.native.reserve_runtime=lambda *a:pytest.fail('Subsecond budget cannot be rounded up')
    with pytest.raises(ValueError,match='EXECUTION_TIME_BUDGET_EXHAUSTED'):
        broker.dispatch('task','session',old['id'],'offline-expired-deadline')
    assert not (parent/'campaign').exists()
