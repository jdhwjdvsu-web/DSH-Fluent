"""Explicit, read-only historical snapshot; never imports it as current work."""
import hashlib
import json
import shutil
import sqlite3
from pathlib import Path
from fastapi import Request,HTTPException
from fastapi.responses import FileResponse
from ..store import now


def capture(source, jobs, target):
    source,jobs,target=Path(source),Path(jobs),Path(target)
    target.mkdir(parents=True,exist_ok=False)
    dbfile=source/'agent/simulation_agent.sqlite3'
    migration=json.loads((source/'migration.json').read_text(encoding='utf8'))
    owner=migration['owner'];records=[];reports=[]
    with sqlite3.connect(dbfile.as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        rows=db.execute('SELECT b.* FROM ui_bindings b JOIN ui_task_owners o ON o.task_id=b.task_id WHERE o.owner_id=?',(owner,)).fetchall()
        for row in rows:
            task=row['task_id'];binding=json.loads(row['payload'])
            messages=[dict(r) for r in db.execute('SELECT id,text,status,result FROM messages WHERE task_id=?',(task,))]
            reviews=[dict(r) for r in db.execute('SELECT * FROM ui_reviews WHERE task_id=?',(task,))]
            drafts=[{**dict(r),'payload':json.loads(r['payload'])} for r in db.execute('SELECT * FROM ui_drafts WHERE task_id=? ORDER BY version',(task,))]
            records.append({'task_id':task,'session_id':binding['session_id'],'goal':binding['goal'],'model_name':binding.get('model',{}).get('name'),'messages':messages,'reviews':reviews,'drafts':drafts})
            for pdf in (source/'reports'/task).glob('*.pdf'):
                key=hashlib.sha256(pdf.read_bytes()).hexdigest();name=key+'.pdf'
                if not (target/name).exists():shutil.copy2(pdf,target/name)
                reports.append({'id':key,'task_id':task,'sha256':key,'bytes':pdf.stat().st_size})
    job_records=[]
    for path in sorted((jobs/'jobs').glob('*/job.json')):
        job=json.loads(path.read_text(encoding='utf8'));spec=job['job_spec'];result=path.parent/'result.json'
        data=json.loads(result.read_text(encoding='utf8')) if result.exists() else None
        job_records.append({'job_id':job['job_id'],'state':job['state'],'campaign_id':spec['campaign_id'],'trial_id':spec['trial_id'],'session_id':spec['session_id'],'parameters':spec['parameters'],'error':job['error'],'result':data,'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    archive={'owner_id':owner,'captured_at':now(),'source':'PRODUCTION_READ_ONLY_SNAPSHOT','read_only':True,'records':records,'jobs':job_records,'reports':reports,'source_database_sha256':hashlib.sha256(dbfile.read_bytes()).hexdigest()}
    (target/'index.json').write_text(json.dumps(archive,ensure_ascii=False),encoding='utf8')
    return owner


def install(app,workspace,security):
    folder=Path(workspace)/'history-archive';index=folder/'index.json'
    def archive(request):
        if not index.exists():return {'read_only':True,'source':'NO_ARCHIVED_HISTORY','records':[],'jobs':[],'reports':[]}
        value=json.loads(index.read_text(encoding='utf8'))
        if security.owner(request)!=value.pop('owner_id'):raise HTTPException(404,'ARCHIVE_NOT_OWNED')
        return value
    @app.get('/api/ui/archive')
    async def get_archive(request:Request):return archive(request)
    @app.get('/api/ui/archive/report/{identifier}')
    async def get_archived_report(identifier:str,request:Request):
        entry=next((r for r in archive(request)['reports'] if r['id']==identifier),None)
        if not entry:raise HTTPException(404,'ARCHIVED_REPORT_NOT_FOUND')
        path=folder/(entry['sha256']+'.pdf')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=entry['sha256']:raise HTTPException(409,'ARCHIVE_CHANGED')
        return FileResponse(path,media_type='application/pdf',filename='DSH-Fluent-history.pdf')
