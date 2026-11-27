"""Execution revisions in the existing Task ledger. Review compilation is solver-free."""
import json
from pathlib import Path
from uuid import uuid5, NAMESPACE_URL

from ..store import now
from .resources import digest,sha,safe_path


class ExecutionVersions:
    def __init__(self,broker):
        self.broker=broker

    @property
    def c(self):return self.broker.controller

    def db_ready(self):
        with self.c.app.state.store.db() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS ui_execution_versions(
                version_id TEXT PRIMARY KEY,task_id TEXT NOT NULL,number INTEGER NOT NULL,
                request_id TEXT NOT NULL,request_sha TEXT NOT NULL,payload TEXT NOT NULL,
                UNIQUE(task_id,request_id),UNIQUE(task_id,number))''')

    def get(self,task,identifier):
        self.db_ready()
        with self.c.app.state.store.db() as db:
            row=db.execute('SELECT * FROM ui_execution_versions WHERE task_id=? AND version_id=?',(task,identifier)).fetchone()
        if not row:raise ValueError('EXECUTION_VERSION_NOT_FOUND')
        return {**dict(row),**json.loads(row['payload'])}

    def _save(self,row):
        fields={k:v for k,v in row.items() if k not in {'payload','task_id','number','version_id','request_id','request_sha'}}
        with self.c.app.state.store.db() as db:
            db.execute('UPDATE ui_execution_versions SET payload=? WHERE version_id=?',(json.dumps(fields,ensure_ascii=False),row['version_id']))

    def campaign_id(self,run):
        """An execution plan ID is never a substitute for the Campaign manifest."""
        if not run or not run.get('output'):return None
        try:
            path=safe_path(self.c.workspace,Path(run['output'])/'campaign.json',exists=True)
            return json.loads(path.read_text(encoding='utf-8'))['campaign_id']
        except (OSError,ValueError,KeyError):
            return None

    def projection(self,task):
        self.db_ready();reviews=self.c.app.state.reviews
        state=reviews.current(task);draft=state['stages']['execution'].get('draft')
        current_id=(draft or {}).get('payload',{}).get('content',{}).get('execution_version_id')
        with reviews.store.db() as db:
            rows=db.execute('SELECT * FROM ui_execution_versions WHERE task_id=? ORDER BY number',(task,)).fetchall()
            decisions=[dict(r) for r in db.execute("SELECT * FROM ui_reviews WHERE task_id=? AND stage='execution'",(task,))]
            drafts=[dict(r) for r in db.execute("SELECT * FROM ui_drafts WHERE task_id=? AND stage='execution' ORDER BY version",(task,))]
        versions=[];seen=set()
        # Legacy execution cards remain first-class history; no migration rewrites.
        for d in drafts:
            content=json.loads(d['payload'])['content'];pid=content.get('plan_id')
            if content.get('execution_version_id') or not pid or d['sha'] in seen:continue
            seen.add(d['sha']);decision=next((r for r in reversed(decisions) if r['draft_sha']==d['sha']),None)
            run=next((r for r in self.broker.runs.values() if r['task']==task and decision and r.get('review_id')==decision['id']),{})
            # The reserved ledger is authoritative if a legacy technical
            # refresh replaced the handle on the same approved draft.
            pid=run.get('plan',pid)
            versions.append(dict(version_id='legacy:'+pid,number=d['version'],execution_sha=d['sha'],plan_id=pid,
                created_at=d['created_at'],status=run.get('status','APPROVED' if decision and decision['decision']=='accept' else 'AWAITING_REVIEW'),
                review_id=decision['id'] if decision else None,campaign_id=self.campaign_id(run),
                version_origin='INITIAL_EXECUTION_DRAFT',legacy=True))
        for row in rows:
            v={**dict(row),**json.loads(row['payload'])};v.pop('payload',None)
            published=next((d for d in reversed(drafts) if json.loads(d['payload'])['content'].get('execution_version_id')==v['version_id']),None)
            if published:
                v['execution_sha']=published['sha'];v['plan_id']=json.loads(published['payload'])['content']['plan_id']
            decision=next((r for r in reversed(decisions) if r['draft_sha']==v.get('execution_sha')),None)
            run=next((r for r in self.broker.runs.values() if r['task']==task and r.get('execution_version_id')==v['version_id']),{})
            status=run.get('status') or ('APPROVED' if decision and decision['decision']=='accept' else 'CHANGES_REQUESTED' if decision else v.get('status','PREPARING'))
            versions.append({k:v.get(k) for k in ('version_id','number','request_id','execution_sha','plan_id','base_execution_sha','created_at')}|
                dict(status=status,review_id=decision['id'] if decision else None,campaign_id=self.campaign_id(run),
                     version_origin='VERSION_LEDGER',
                     plan_object=v['plan_object'],compile_mode='RECORDED_EVIDENCE_NO_SOLVER'))
        current=next((v for v in versions if v['version_id']==current_id),None)
        if not current and draft:current=next((v for v in reversed(versions) if v.get('execution_sha')==draft['sha']),None)
        return dict(versions=versions,execution_versions=versions,current_execution_version=current)

    def ensure_available(self,task):
        with self.c.app.state.store.db() as db:
            if db.execute("SELECT 1 FROM messages WHERE task_id=? AND status IN ('queued','enqueued','running')",(task,)).fetchone():
                raise ValueError('EXECUTION_VERSION_BUSY')
            if db.execute("SELECT 1 FROM tool_receipts WHERE task_id=? AND state IN ('RUNNING','UNKNOWN')",(task,)).fetchone():
                raise ValueError('EXECUTION_VERSION_UNCERTAIN')
        for r in list(self.broker.runs.values()):
            if r['task']!=task:continue
            actual=self.broker.status(task,r['plan'])
            if actual['status']=='RUNNING':raise ValueError('EXECUTION_VERSION_BUSY')
            if actual['status']=='RECOVERY_REQUIRED_NO_AUTOMATIC_RETRY':raise ValueError('EXECUTION_VERSION_UNCERTAIN')
            if any(j.get('worker_state') in {'ORPHANED','UNKNOWN'} and not j.get('termination_confirmed') for j in actual['jobs']):
                raise ValueError('EXECUTION_VERSION_UNCERTAIN')

    def validate_recorded(self,task,item,path):
        c=self.c;resources={k:sha(p) for k,p in c.resources(task).items()}
        if item.get('task')!=task or item.get('session')!=c.app.state.store.task(task)['session_id'] or item.get('resources')!=resources:
            raise ValueError('EXECUTION_VERSION_EVIDENCE_INVALID')
        profile=item['profile']
        if profile.get('case_sha256')!=resources.get('case') or profile.get('signature_sha256')!=digest(profile['signature']):
            raise ValueError('EXECUTION_VERSION_EVIDENCE_INVALID')
        if sha(self.evidence_path(item['raw_path']))!=item['raw_sha256']:
            raise ValueError('EXECUTION_VERSION_EVIDENCE_INVALID')

    def evidence_path(self,path):
        p=Path(path)
        # Only pinned original-plan evidence is passed here. A prior Web instance
        # has its own immutable evidence directory under the same owned root.
        historical=self.c.root/'evidence/ui-v05'
        if p.is_relative_to(historical):return safe_path(historical,p,exists=True)
        return self.broker._evidence_path(p)

    def recorded(self,task,base_plan):
        c=self.c
        for p,expected in base_plan['files'].items():
            if sha(self.evidence_path(p))!=expected:raise ValueError('EXECUTION_VERSION_EVIDENCE_INVALID')
        for p in base_plan['files']:
            path=Path(p)
            if path.suffix!='.json' or not path.is_relative_to(c.workspace):continue
            item=json.loads(path.read_text(encoding='utf-8'))
            if isinstance(item,dict) and {'profile','raw_path','resources','generation'}<=item.keys():
                self.validate_recorded(task,item,path);return item,path
        raise ValueError('EXECUTION_VERSION_EVIDENCE_INVALID')

    def create(self,task,request_id,base_sha,plan_object):
        if "material_followup" in plan_object:
            from .material_followup import create
            return create(self,task,request_id,base_sha,plan_object)
        from .model_execution import PlanObject,mapping_contract,compile_plan
        c=self.c;reviews=c.app.state.reviews;self.db_ready()
        request_sha=digest([base_sha,plan_object]);identifier='execution-version-'+uuid5(NAMESPACE_URL,task+':'+request_id).hex
        with reviews.store.db() as db:
            old=db.execute('SELECT version_id,request_sha FROM ui_execution_versions WHERE task_id=? AND request_id=?',(task,request_id)).fetchone()
        if old:
            if old['request_sha']!=request_sha:raise ValueError('IDEMPOTENCY_CONFLICT')
            row=self.get(task,old['version_id'])
            if row.get('execution_sha'):
                stage=reviews.current(task)['stages']['execution']
                path=safe_path(c.workspace,c.workspace/'execution-plan-records'/(row['plan_id']+'.json'),exists=True)
                prepared=json.loads(path.read_text(encoding='utf-8'))
                # A separately qualified platform release may refresh an unapproved
                # technical compilation. Scientific content and the review SHA stay fixed.
                if (stage['status']!='AWAITING_REVIEW' or stage['draft']['sha']!=row['execution_sha']
                        or prepared['code']==c.code_identity()):return self.projection(task),False
        else:
            state=reviews.current(task);base=state['stages']['execution'].get('draft')
            if not base or base['sha']!=base_sha:raise ValueError('EXECUTION_VERSION_BASE_CHANGED')
            reviews.require(task,'mapping');self.ensure_available(task)
            original=base['payload']['content']['plan_object'];value=PlanObject.model_validate(plan_object)
            if mapping_contract(value.model_dump(mode='json'))!=mapping_contract(original):raise ValueError('EXECUTION_VERSION_MAPPING_CHANGED')
            plan_id=base['payload']['content']['plan_id']
            path=safe_path(c.workspace,c.workspace/'execution-plan-records'/(plan_id+'.json'),exists=True)
            original_plan=json.loads(path.read_text(encoding='utf-8'))
            if original_plan['task']!=task or digest(original_plan['payload'])!=original_plan['sha256']:raise ValueError('EXECUTION_VERSION_EVIDENCE_INVALID')
            item,snapshot_path=self.recorded(task,original_plan)
            row=dict(version_id=identifier,task_id=task,request_id=request_id,request_sha=request_sha,
                plan_id='execution-'+uuid5(NAMESPACE_URL,identifier).hex,
                base_execution_sha=base_sha,plan_object=value.model_dump(mode='json'),created_at=now(),status='PREPARING',
                source_plan=str(path),source_plan_sha256=sha(path),snapshot_path=str(snapshot_path),snapshot_sha256=sha(snapshot_path),
                prior_sha=state['stages']['prior']['draft']['sha'],mapping_sha=state['stages']['mapping']['draft']['sha'],
                inherited_reviews={s:state['stages'][s]['review']['id'] for s in ('prior','mapping')})
            with reviews.store.db() as db:
                number=max(db.execute('SELECT COALESCE(MAX(number),0) FROM ui_execution_versions WHERE task_id=?',(task,)).fetchone()[0],
                           db.execute("SELECT COALESCE(MAX(version),0) FROM ui_drafts WHERE task_id=? AND stage='execution'",(task,)).fetchone()[0])+1
                row['number']=number
                fields={k:v for k,v in row.items() if k not in {'task_id','number','version_id','request_id','request_sha'}}
                db.execute('INSERT INTO ui_execution_versions VALUES(?,?,?,?,?,?)',(identifier,task,number,request_id,request_sha,json.dumps(fields,ensure_ascii=False)))
        self.ensure_available(task)
        self.validate_inherited(row)
        snapshot_path=safe_path(c.workspace,row['snapshot_path'],exists=True)
        if sha(snapshot_path)!=row['snapshot_sha256'] or sha(Path(row['source_plan']))!=row['source_plan_sha256']:
            raise ValueError('EXECUTION_VERSION_EVIDENCE_INVALID')
        item=json.loads(snapshot_path.read_text(encoding='utf-8'));self.validate_recorded(task,item,snapshot_path)
        plan_id='execution-'+uuid5(NAMESPACE_URL,identifier).hex
        try:
            public=compile_plan(self.broker,task,c.app.state.store.task(task)['session_id'],row['snapshot_sha256'],row['plan_object'],
                recorded=(item,snapshot_path),version_id=identifier,identifier=plan_id,
                expected_contract=reviews.current(task)['stages']['execution']['draft']['payload']['content']['compiled_contract'] if row.get('execution_sha') else None)
        except (ValueError,OSError) as exc:
            row.update(status='COMPILE_FAILED',error=str(exc)[:300]);self._save(row)
            raise
        draft=reviews.current(task)['stages']['execution']['draft']
        row.update(plan_id=public['id'],execution_sha=draft['sha'],status='AWAITING_REVIEW');self._save(row)
        c.app.state.store.event(task,'ui.execution_version.created',dict(version_id=identifier,number=row['number'],execution_sha=draft['sha'],solver_started=False,technical_refresh=bool(old)))
        return self.projection(task),not bool(old)

    def validate_inherited(self,row):
        state=self.c.app.state.reviews.current(row['task_id'])
        for s,key in [('prior','prior_sha'),('mapping','mapping_sha')]:
            stage=state['stages'][s]
            if stage['status']!='REVIEWED' or stage['draft']['sha']!=row[key] or stage['review']['id']!=row['inherited_reviews'][s]:
                raise ValueError('EXECUTION_VERSION_MAPPING_CHANGED')

    def preflight(self,task,session,plan_id,run):
        from .model_execution import compile_plan
        row=self.get(task,run['execution_version_id']);self.validate_inherited(row)
        if 'material_followup' in row['plan_object']:
            from .material_followup import preflight
            return preflight(self,task,session,plan_id,run)
        path=Path(row['snapshot_path'])
        if sha(path)!=row['snapshot_sha256']:raise ValueError('EXECUTION_VERSION_EVIDENCE_INVALID')
        self.validate_recorded(task,json.loads(path.read_text(encoding='utf-8')),path)
        self.broker.recovering_tasks.add(task)
        try:
            self.c.app.state.store.event(task,'ui.recovery.started',{'code':'APPROVED_EXECUTION_VERSION_PREFLIGHT','version_id':row['version_id']})
            result=None
            for name,args in [('fluent_connect',{}),('simulation_scan',{})]:
                if time_remaining(run)<=0:raise ValueError('EXECUTION_TIME_BUDGET_EXHAUSTED')
                result=self.c.tools.call(name,args,task_id=task,session_id=session,call_id='version-preflight-'+uuid5(NAMESPACE_URL,row['version_id']+name+now()).hex)
                self.c.app.state.store.event(task,'tool.result',result)
                if not result.get('ok'):raise ValueError(result.get('error',{}).get('code','EXECUTION_VERSION_PREFLIGHT_FAILED'))
            approved=self.c.app.state.reviews.require(task,'execution')
            content=approved['draft']['payload']['content']
            if content.get('execution_version_id')!=row['version_id'] or content['plan_object']!=row['plan_object']:
                raise ValueError('EXECUTION_VERSION_COMPILED_CONTRACT_CHANGED')
            compiled=compile_plan(self.broker,task,session,result['data']['snapshot_id'],row['plan_object'],
                version_id=row['version_id'],identifier=plan_id,publish=False,expected_contract=content['compiled_contract'])
            # Approval binds the scientific contract, never a historical endpoint.
            self.broker.plans[plan_id][0]['seconds']=row['plan_object']['seconds']
            self.broker._persist_plan(self.broker.plans[plan_id][0],self.broker.plans[plan_id][2])
            self.c.app.state.store.event(task,'ui.recovery.completed',{'code':'EXECUTION_VERSION_PREFLIGHT_COMPLETE','version_id':row['version_id']})
        finally:self.broker.recovering_tasks.discard(task)


def time_remaining(run):
    import time
    return run['deadline_utc']-time.time()
