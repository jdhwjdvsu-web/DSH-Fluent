"""Current-task experiment reports. Generation never dispatches an Agent or Job."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import FileResponse
from ..store import now
from .observability import monitor,select_execution


def capture_summary(value):
    if not value:return None
    history=value.get('history') or {}
    return {**{k:v for k,v in value.items() if k!='history'},'history':{k:v for k,v in history.items() if k!='records'},'record_count':len(history.get('records',[]))}


def snapshot(app,task_id,execution_version='current'):
    state=app.state.reviews.current(task_id);controller=getattr(app.state,'capability',None)
    selected=select_execution(app,task_id,execution_version)
    if selected:
        with app.state.store.db() as db:
            row=db.execute("SELECT * FROM ui_drafts WHERE task_id=? AND stage='execution' AND sha=? ORDER BY version DESC LIMIT 1",(task_id,selected['execution_sha'])).fetchone()
            review=db.execute("""SELECT r.*, a.payload AS authority_payload FROM ui_reviews r
                LEFT JOIN ui_review_authorities a ON a.review_id=r.id
                WHERE r.task_id=? AND r.stage='execution' AND r.draft_sha=?
                ORDER BY r.rowid DESC LIMIT 1""",(task_id,selected['execution_sha'])).fetchone()
        if row:
            draft=dict(row);draft['payload']=json.loads(draft['payload'])
            decision=dict(review) if review else None
            if decision:
                authority=decision.pop('authority_payload')
                if authority:decision['authority']=json.loads(authority)
            state['stages']['execution']={'draft':draft,'review':decision,
                'status':'REVIEWED' if review and review['decision']=='accept' else 'AWAITING_REVIEW'}
    data=monitor(app,task_id,0,10000,execution_version)
    while data['has_more']:
        page=monitor(app,task_id,data['next_cursor'],10000,execution_version)
        data['points'].extend(page['points']);data.update(next_cursor=page['next_cursor'],has_more=page['has_more'])
    stages=state['stages'];draft=(stages['execution'].get('draft') or stages['mapping'].get('draft') or {}).get('payload',{}).get('content',{})
    plan=draft.get('plan_object') or {};proposal=plan.get('proposal') or {}
    runs=data['runs'];jobs=data['jobs']
    verification=[r.get('result',{}).get('summary',{}).get('verification') for r in runs]
    verification=[v for v in verification if v and v.get('status')!='NOT_APPLICABLE_DIAGNOSTIC']
    diagnostics=[{'job_id':j['job_id'],'error':j.get('error'),'solver_diagnostics':(j.get('result') or {}).get('solver_diagnostics'),
                  'thermal_guard':(j.get('result') or {}).get('thermal_guard'),'diagnostic_capture':capture_summary((j.get('result') or {}).get('diagnostic_capture'))} for j in jobs]
    # A campaign may fail before a Worker accepts any Job. Keep that controller
    # failure distinct from missing scientific results and from historical Jobs.
    diagnostics.extend({'plan_id':r['plan'],'execution_version_id':r.get('execution_version_id'),
                        'status':r['status'],'phase':r.get('phase'),'error':r['error'],
                        'source':'persisted_execution_run','job_ids':[j['job_id'] for j in r.get('jobs',[])]}
                       for r in runs if r.get('error'))
    elapsed=[(j.get('result') or {}).get('elapsed_seconds') for j in jobs]
    recorded_elapsed=sum(elapsed) if elapsed and all(isinstance(v,(int,float)) for v in elapsed) else None
    final_temperatures={}
    for p in data['points']:
        if p.get('sample_scope')!='current_job' or not p.get('temperatures'):continue
        previous=final_temperatures.get(p['job_id'])
        if previous and previous['iteration']>=p['iteration']:continue
        final_temperatures[p['job_id']]={k:p.get(k) for k in (
            'job_id','iteration','added_iteration','temperatures','observed_at','source')}
    return dict(schema_version=1,task_id=task_id,generated_at=now(),identity=state['binding'],
        execution_version=selected['version_id'] if selected else 'all',execution_version_details=selected,
        scientific_configuration={'plan_object':plan,'reviews':stages,'identity_status':state['identity_status']},
        calculation_parameters=draft.get('compiled_contract') or proposal.get('solver_requirements') or {'status':'NOT_AVAILABLE'},
        diagnostic_experiments=[r.get('result',{}).get('summary') for r in runs if r.get('result',{}).get('summary',{}).get('experiment_mode')=='SINGLE_POINT_DIAGNOSTIC'],
        material_experiments=[r['result']['summary']['material_comparison'] for r in runs
                              if r.get('result',{}).get('summary',{}).get('material_comparison')],
        fixed_grid_experiments=[r['result']['summary'] for r in runs if r.get('result',{}).get('summary',{}).get('experiment_mode')=='FIXED_GRID_OPTIMIZATION'],
        fixed_grid_closeouts=[r['closeout'] for r in runs if r.get('closeout')],
        monitor=data,temperature_results=list(final_temperatures.values()) or {'status':'NOT_AVAILABLE'},
        gate=[{'job_id':j['job_id'],'gate':j.get('gate'),'convergence':(j.get('result') or {}).get('convergence'),
                            'thermal_guard':(j.get('result') or {}).get('thermal_guard'),'diagnostic_capture':capture_summary((j.get('result') or {}).get('diagnostic_capture'))} for j in jobs] or {'status':'NOT_RUN'},
        budget={'approved':proposal.get('termination') or {'status':'NOT_AVAILABLE'},
                'compiled':draft.get('compiled_contract',{}).get('budget'),
                'reserved_jobs':len(jobs),'elapsed_seconds':recorded_elapsed},
        verification=verification or {'status':'NOT_RUN','verified':False},diagnostics=diagnostics,
        completeness={'calculation':'IN_PROGRESS' if any(j.get('worker_state') in {'CREATED','RUNNING'} for j in jobs) else 'RECORDED' if jobs else 'FAILED_BEFORE_JOB' if any(r.get('error') for r in runs) else 'NOT_RUN',
                      'curves':'AVAILABLE' if data['points'] else 'NOT_AVAILABLE',
                      'independent_verification':'AVAILABLE' if verification else 'NOT_RUN',
                      'note':'Only persisted observations are included. Missing measurements and sample timestamps are not inferred.'},
        pdf_url=f'/api/ui/tasks/{task_id}/report.pdf')


def generate(app,root,workspace,task_id,execution_version='current'):
    from dsh_fluent.history import atomic_json
    from ..capability_unlock.resources import safe_path
    value=snapshot(app,task_id,execution_version)
    directory=safe_path(workspace,Path(workspace)/'reports'/task_id)
    directory.mkdir(parents=True,exist_ok=True)
    stem=uuid4().hex;source=directory/(stem+'.json');output=directory/(stem+'.pdf')
    atomic_json(source,value)
    assets=Path(root).parent/'runtime-assets.json'
    configuration=json.loads(assets.read_text(encoding='utf-8')) if assets.is_file() else {}
    python=configuration.get('report_python',sys.executable)
    try:
        result=subprocess.run([python,'-I','-B',str(Path(root)/'scripts/render_task_report.py'),str(source),str(output)],
            capture_output=True,timeout=90,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (OSError,subprocess.TimeoutExpired):raise HTTPException(503,'REPORT_RUNTIME_UNAVAILABLE') from None
    if result.returncode or not output.is_file():raise HTTPException(503,'REPORT_GENERATION_FAILED')
    return output


def install(app,root,workspace,owned):
    @app.get('/api/ui/tasks/{task_id}/report')
    async def get_report(task_id:str,execution_version:str='current'):
        owned(task_id);return await asyncio.to_thread(snapshot,app,task_id,execution_version)
    @app.get('/api/ui/tasks/{task_id}/report.pdf')
    async def get_pdf(task_id:str,execution_version:str='current'):
        owned(task_id)
        output=await asyncio.to_thread(generate,app,root,workspace,task_id,execution_version)
        return FileResponse(output,media_type='application/pdf',filename='DSH-Fluent-'+task_id+'.pdf')
