"""Read-only task projections over native events and existing Worker evidence."""
from datetime import datetime, timezone
import json
import math
from pathlib import Path

from ..store import now
from ..capability_unlock.resources import safe_path


def activity(app, task_id):
    store=app.state.store;task=store.task(task_id)
    with store.db() as db:
        rows=db.execute('SELECT * FROM events WHERE task_id=? ORDER BY id DESC LIMIT 500',(task_id,)).fetchall()
        message=db.execute('SELECT * FROM messages WHERE task_id=? ORDER BY rowid DESC LIMIT 1',(task_id,)).fetchone()
    rows=list(reversed(rows))
    bridge=app.state.bridges.get(task_id)
    live=bool(bridge and bridge.proc and bridge.proc.returncode is None)
    state='idle';tool=None;error=None;recovery=None;since=task['created_at']
    for row in rows:
        p=json.loads(row['payload']);kind=row['kind'];typ=p.get('type') if kind=='session.event' else kind
        next_state=None
        if typ in {'turn/start','llm/start','user.message','ui.system_notification'}:next_state='thinking';error=None;recovery=None
        elif typ in {'tool/call','tool.call'}:next_state='tool_running';tool=p.get('name') or p.get('data',{}).get('name')
        elif typ in {'tool/result','tool.result','llm/end'}:next_state='thinking';tool=None
        elif typ in {'approval/asked','bridge.native.approval_pending','bridge.native.question_pending'}:next_state='waiting'
        elif typ=='ui.recovery.started':next_state='recovering';recovery=p.get('code');error=None
        elif typ=='ui.recovery.completed':next_state='completed';recovery=None;error=None
        elif typ=='turn/end':
            reason=p.get('data',{}).get('reason',{})
            next_state='failed' if reason.get('kind')=='error' else 'completed'
            if next_state=='failed':error={'code':reason.get('error',{}).get('code','AGENT_TURN_FAILED'),'retryable':False}
        elif typ=='bridge.idle':next_state='completed'
        elif typ=='message.failed':next_state='failed';error={'code':p.get('code','AGENT_TURN_FAILED'),'retryable':False}
        elif typ=='ui.execution.diagnostic':next_state='failed';error={'code':p.get('code') or p.get('error','EXECUTION_DIAGNOSTIC'),'retryable':False};recovery=None
        elif typ=='RUNTIME_LOST':next_state='disconnected';recovery='RUNTIME_LOST'
        if next_state and next_state!=state:state=next_state;since=row['created_at']
    if message and message['status']=='agent_idle' and state in {'idle','thinking','completed'}:state='completed'
    running=app.state.running.get(task_id)
    if running and not running.done() and state in {'idle','completed'}:state='thinking'
    elif not live and state in {'thinking','tool_running','recovering'}:state='disconnected';recovery='RUNTIME_LOST'
    controller=getattr(app.state,'capability',None)
    if controller and task_id in controller.execution.recovering_tasks:state='recovering';recovery='APPROVED_PLAN_TECHNICAL_REFRESH'
    runs=[controller.execution.status(task_id,r['plan']) for r in controller.execution.runs.values() if r['task']==task_id] if controller else []
    job_state=next((j.get('worker_state',j.get('state')) for r in reversed(runs) for j in reversed(r.get('jobs',[]))),None)
    if job_state in {'CREATED','RUNNING'} and state in {'idle','completed'}:state='waiting'
    timestamp=now()
    elapsed=max(0,(datetime.fromisoformat(timestamp)-datetime.fromisoformat(since)).total_seconds())
    return dict(schema_version=1,task_id=task_id,session_id=task['session_id'],state=state,since=since,
                last_activity_at=rows[-1]['created_at'] if rows else None,server_time=timestamp,
                elapsed_seconds=elapsed,last_event_id=rows[-1]['id'] if rows else 0,tool_name=tool,
                connection='connected' if live else 'disconnected' if rows and message else 'not_started',
                recovery=recovery,error=error,job_state=job_state)


def select_execution(app,task_id,execution_version):
    controller=getattr(app.state,'capability',None)
    if not controller or execution_version in (None,'all'):return None
    value=controller.execution.versions.projection(task_id)
    if execution_version=='current':return value['current_execution_version']
    selected=next((v for v in value['versions'] if v['version_id']==execution_version),None)
    if not selected:raise ValueError('EXECUTION_VERSION_NOT_FOUND')
    return selected


def monitor(app,task_id,after=0,limit=2000,execution_version=None):
    controller=getattr(app.state,'capability',None);store=app.state.store
    runs=[controller.execution.status(task_id,r['plan']) for r in controller.execution.runs.values() if r['task']==task_id] if controller else []
    selected=select_execution(app,task_id,execution_version)
    if selected:runs=[r for r in runs if r['plan']==selected['plan_id']]
    jobs=[];samples=[]
    assets=controller.root.parent/'runtime-assets.json' if controller else None
    jobs_root=Path(json.loads(assets.read_text(encoding='utf-8'))['primary_jobs_root']) if assets and assets.is_file() else None
    seen=set()
    for run in runs:
        for job in run.get('jobs',[]):
            jid=job.get('job_id')
            if not jid or jid in seen:continue
            seen.add(jid);job=dict(job);jobs.append(job)
            result=job.get('result') or {};folder=None;doc={};raw_temperatures=[];counter_logs=[]
            recorded_temperatures=[s for s in result.get('temperature_history',[]) if s.get('temperatures')]
            if jobs_root:
                folder=safe_path(jobs_root,jobs_root/'jobs'/jid)
                path=folder/'job.json'
                if path.is_file():
                    doc=json.loads(path.read_text(encoding='utf-8'))
                    job.update({k:doc.get(k) for k in ('created_at','updated_at','started_at','finished_at','error')})
            capture=(result.get('diagnostic_capture') or {}).get('history',{})
            spec=doc.get('job_spec',{}).get('experiment_spec',{})
            contract=spec.get('execution_contract') or {}
            grid=contract.get('fixed_grid')
            native_capture=bool(contract.get('diagnostic_capture'))
            live_capture=grid or (contract.get('diagnostic_capture') or {}).get('native_fields')
            thermal_config=spec.get('solver',{}).get('thermal_guard') or {}
            temp_names=thermal_config.get('temperature_reports',[])
            if grid or native_capture:
                job['plan_id']=run['plan']
                job['remaining_budget_seconds']=run.get('remaining_budget_seconds')
                directions=job.get('parameters') or {}
                try:
                    job['inlet_angles_deg']=[round(math.degrees(math.atan2(
                        next(v for k,v in directions.items() if k.startswith('ambient_inlet_'+side+'_flow_direction_y_')),
                        next(v for k,v in directions.items() if k.startswith('ambient_inlet_'+side+'_flow_direction_x_')))),7)
                        for side in ('plus','minus')]
                except (StopIteration,TypeError,ValueError):pass
                guard=result.get('thermal_guard') or {}
                checks=sorted((folder/'iteration_checks').glob('*.json')) if folder else []
                if not guard and len(checks)==1:
                    try:
                        sealed=json.loads(checks[0].read_text(encoding='utf8'))
                        if sealed:guard=sealed[-1]['thermal_guard']
                    except (OSError,KeyError,ValueError):pass
                job['thermal_guard']=guard
            def add(key,iteration,residuals=None,temperatures=None,source=None,observed_at=None,balances=None):
                samples.append((jid+':'+key,dict(job_id=jid,trial_id=job.get('trial_id'),iteration=iteration,
                    residuals=residuals or {},temperatures=temperatures or {},gate=job.get('gate'),
                    **({'balances':balances} if balances else {}),
                    observed_at=observed_at,elapsed_seconds=None,source=source)))
            diagnostics=result.get('solver_diagnostics') or {}
            rows=diagnostics.get('residual_rows',[])
            if folder:
                logs=sorted((folder/'solver_stdout').glob('*.log'))
                if logs:
                    from dsh_fluent.solver_diagnostics import diagnose_stdout
                    for path in logs:
                        path=safe_path(jobs_root,path,exists=True)
                        observed=datetime.fromtimestamp(path.stat().st_mtime,timezone.utc).isoformat()
                        stdout=path.read_text(encoding='utf-8',errors='replace')
                        counter_logs.append(stdout)
                        parsed=diagnose_stdout(stdout)
                        for i,row in enumerate(parsed['residual_rows']):
                            add('residual:'+path.name+':'+str(i),row['iteration'],row['values'],source='worker/solver_stdout/'+path.name,observed_at=observed)
                        # Every serialized extension emits a measured window.
                        # Replay all windows, not only the last payload, so a
                        # late reconnect can recover the same observations.
                        try:
                            from dsh_fluent.codegen import RESULT_MARKER, extract_result_payload, normalize_computed_reports, parse_last_residuals
                            names=set(temp_names)
                            if native_capture and thermal_config:names.add(thermal_config['heat_net_report'])
                            chunk=[]
                            for line in stdout.splitlines():
                                chunk.append(line)
                                if not line.startswith(RESULT_MARKER):continue
                                segment='\n'.join(chunk);chunk=[]
                                payload=extract_result_payload(segment)
                                raw=payload.get('thermal_history_raw',[])
                                last=(parse_last_residuals(segment) or {}).get('iteration')
                                for i,sample in enumerate(raw):
                                    raw_temperatures.append({'iteration':last-len(raw)+i+1 if last is not None else None,
                                        'temperatures':normalize_computed_reports(sample,names),'source':'worker/solver_stdout:thermal_history_raw'})
                        except (ValueError,KeyError,TypeError):pass
                    rows=[]
            from .iteration_counts import iteration_counts,live_grid_progress
            counts=iteration_counts(result,spec,counter_logs)
            records=capture.get('records',[])
            source='worker/result.json:diagnostic_capture'
            if live_capture and folder and job.get('worker_state')=='RUNNING' and not result:
                records=live_grid_progress(counts,folder,spec)
                source='worker/native_report_file:contiguous_iterations'
            if native_capture and thermal_config:
                mass_in=thermal_config['mass_in_report'];mass_out=thermal_config['mass_out_report']
                for row in records:
                    reports=row['reports']; iteration=row['native_iteration']
                    if mass_in not in reports or mass_out not in reports:continue
                    incoming,outgoing=reports[mass_in],reports[mass_out]
                    error=abs(incoming+outgoing)/max(abs(incoming),abs(outgoing),1e-15)
                    add('balance:mass:'+str(iteration),iteration,source=source,
                        balances={'质量相对误差':{'value':error,'unit':'1'}})
                # Fluent report files expose boundary heat flow. Gate uses the
                # computed Net including sources from measured segment windows.
                for row in raw_temperatures:
                    heat=(row.get('temperatures') or {}).get(thermal_config['heat_net_report'])
                    if heat is None or row['iteration'] is None:continue
                    relative=abs(heat['value'])/thermal_config['heat_source_W']
                    add('balance:heat:'+str(row['iteration']),row['iteration'],source='worker/solver_stdout:thermal_history_raw',
                        balances={'热量相对误差':{'value':relative,'unit':'1'}})
            native_temperatures=[{'iteration':r['native_iteration'],
                'temperatures':{k:{'value':v,'unit':'K'} for k,v in r['reports'].items() if k in temp_names},
                'source':source} for r in records]
            if grid or native_capture:
                raw_temperatures=[]
                recorded_temperatures=native_temperatures
            else:
                recorded_temperatures=native_temperatures+recorded_temperatures
            job.update(counts)
            for i,row in enumerate(rows):add('result-residual:'+str(i),row['iteration'],row['values'],source='worker/result.json')
            # Result metadata may supply the final window as well. Prefer its
            # values without duplicating the same measured native iteration.
            temperatures=list({(r.get('iteration') if r.get('iteration') is not None else ('unknown',i)):r
                               for i,r in enumerate(raw_temperatures+recorded_temperatures)}.values())
            temperatures.sort(key=lambda r:(r.get('iteration') is None,r.get('iteration') or 0))
            temperature_source='worker/result.json:temperature_history' if recorded_temperatures else 'worker/solver_stdout:thermal_history_raw'
            for i,row in enumerate(temperatures):
                key='temperature:iteration:'+str(row['iteration']) if grid or native_capture else 'temperature:'+str(i)
                add(key,row.get('iteration'),temperatures=row.get('temperatures'),source=row.get('source',temperature_source))
            if not temperatures and not grid:
                values={k:v for k,v in result.get('reports',{}).items() if isinstance(v,dict) and v.get('unit') in {'K','degC','C'}}
                if values:add('temperature-final',result.get('iterations_actual',result.get('iterations')),temperatures=values,source='worker/result.json:reports')
    with store.db() as db:
        db.execute('CREATE TABLE IF NOT EXISTS monitor_samples(id INTEGER PRIMARY KEY AUTOINCREMENT,task_id TEXT,source_key TEXT,payload TEXT,UNIQUE(task_id,source_key))')
        for job in jobs:
            # A truncated/rewound file must not turn an older checkpoint into
            # current progress after a browser restart. Keep the original sample
            # cursors; history supplies a native observation, never added work.
            cached=db.execute('SELECT payload FROM monitor_samples WHERE task_id=? AND source_key LIKE ?',
                              (task_id,job['job_id']+':%')).fetchall()
            from .iteration_counts import counter
            latest=max((n for row in cached if (n:=counter(json.loads(row['payload']).get('iteration'))) is not None),default=None)
            native=job.get('native_iteration_latest')
            if latest is not None and native is not None and latest>native:
                job.update(iterations_added=None,native_iteration_latest=latest,
                           segment_index=None,segment_iterations_completed=None,segment_iterations_requested=None,
                           counter_source='unknown',counter_status='last_verified')
        for key,sample in samples:
            if sample['temperatures'] and sample['iteration'] is not None:
                old=db.execute('SELECT payload FROM monitor_samples WHERE task_id=? AND source_key=?',(task_id,key)).fetchone()
                if old and json.loads(old['payload']).get('iteration')!=sample['iteration']:
                    # Legacy keys used a sliding-window index. Preserve those
                    # records; a later window must receive a new cursor ID.
                    key=sample['job_id']+':temperature:iteration:'+str(sample['iteration'])
            db.execute('INSERT OR IGNORE INTO monitor_samples(task_id,source_key,payload) VALUES(?,?,?)',(task_id,key,json.dumps(sample,allow_nan=False)))
            if sample['temperatures']:
                old=db.execute('SELECT payload FROM monitor_samples WHERE task_id=? AND source_key=?',(task_id,key)).fetchone()
                if old and not json.loads(old['payload']).get('temperatures') and not json.loads(old['payload']).get('residuals'):
                    # Backfill a legacy EMPTY projection from original measured
                    # stdout, preserving its cursor ID and immutable source files.
                    db.execute('UPDATE monitor_samples SET payload=? WHERE task_id=? AND source_key=?',
                        (json.dumps(sample,allow_nan=False),task_id,key))
        condition='';params=[task_id,after]
        if selected:
            condition=' AND ('+' OR '.join('source_key LIKE ?' for j in jobs)+')' if jobs else ' AND 0'
            params.extend(j['job_id']+':%' for j in jobs)
        rows=db.execute('SELECT id,payload FROM monitor_samples WHERE task_id=? AND id>?'+condition+' ORDER BY id LIMIT ?',(*params,limit+1)).fetchall()
    points=[dict(id=r['id'],**json.loads(r['payload'])) for r in rows[:limit]]
    from .iteration_counts import scope_samples
    points=scope_samples(points,jobs)
    return dict(schema_version=1,task_id=task_id,server_time=now(),points=points,
                execution_version=selected['version_id'] if selected else 'all',
                next_cursor=points[-1]['id'] if points else after,has_more=len(rows)>limit,jobs=jobs,runs=runs,
                availability='available' if samples else 'pending' if runs else 'not_started')


def compact_job(job):
    """Keep live state and final metadata; time series use monitor cursors."""
    result=job.get('result')
    if not result:return job
    keys=('name','status','parameters','objective_value','objective_unit','reports',
          'residuals','execution_context','diagnostic_numerical_readback','iterations_actual',
          'last_iteration_number','thermal_guard','elapsed_seconds','stop_reason')
    return {**job,'result':{k:result[k] for k in keys if k in result}}


def compact_runs(runs):
    values=[]
    for run in runs:
        value={**run,'jobs':[compact_job(job) for job in run.get('jobs',[])]}
        result=run.get('result')
        if result and 'points' in result.get('summary',{}):
            summary=result['summary']
            value['result']={**result,'summary':{**summary,
                'points':[{k:v for k,v in point.items() if k!='solver_diagnostics'} for point in summary['points']]}}
        values.append(value)
    return values


def install(app,owned):
    from fastapi import HTTPException, Query
    def reconcile():
        controller=getattr(app.state,'capability',None)
        if not controller:return
        with app.state.store.db() as db:
            rows=db.execute("SELECT * FROM tool_receipts WHERE state='UNKNOWN'").fetchall()
        for row in rows:
            with controller.operations.db() as db:
                operation=db.execute('SELECT * FROM operations WHERE task=? AND key=?',(row['task_id'],row['call_id'])).fetchone()
            if operation and operation['state']=='COMPLETED':
                result={'ok':True,'tool':row['name'],'task_id':row['task_id'],'call_id':row['call_id'],
                    'session_id':app.state.store.task(row['task_id'])['session_id'],'data':json.loads(operation['result']),
                    'source':{'kind':'DURABLE_OPERATION_RECEIPT','replayed':False}}
                app.state.store.complete_tool(row['task_id'],row['call_id'],result)
                app.state.store.event(row['task_id'],'tool.result',result,key='tool-result:'+row['call_id'])
    app.state.reconcile_tool_receipts=reconcile
    @app.get('/api/ui/tasks/{task_id}/activity')
    async def get_activity(task_id:str):owned(task_id);return activity(app,task_id)
    @app.get('/api/ui/tasks/{task_id}/operations')
    async def operations(task_id:str):
        owned(task_id)
        return {'operations':app.state.store.tool_receipts(task_id),'server_time':now()}
    @app.get('/api/ui/tasks/{task_id}/monitor')
    async def get_monitor(task_id:str,after:int=0,limit:int=Query(default=2000,ge=1,le=10000),execution_version:str|None=None,compact:bool=False):
        owned(task_id)
        if after<0:raise HTTPException(422,'INVALID_CURSOR')
        data=monitor(app,task_id,after,limit,execution_version)
        if compact:
            data.update(jobs=[compact_job(job) for job in data['jobs']],runs=compact_runs(data['runs']))
        return data
