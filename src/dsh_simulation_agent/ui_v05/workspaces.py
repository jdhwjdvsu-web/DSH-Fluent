"""Browser-window workspaces, separate from native Task/Fluent Sessions."""
from uuid import uuid4
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from ..store import now


class OpenWorkspace(BaseModel):
    model_config=ConfigDict(extra='forbid')
    launch_id: str=Field(pattern=r'^[a-f0-9]{32}$')


class BindTask(BaseModel):
    model_config=ConfigDict(extra='forbid')
    task_id: str | None=None


def install(app,security,control):
    store=app.state.store
    with store.db() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS ui_window_workspaces(
            id TEXT PRIMARY KEY,launch_id TEXT UNIQUE NOT NULL,owner_id TEXT NOT NULL,
            task_id TEXT,created_at TEXT NOT NULL)''')

    def read(identifier,owner):
        with store.db() as db:
            row=db.execute('SELECT * FROM ui_window_workspaces WHERE id=? AND owner_id=?',(identifier,owner)).fetchone()
        if not row:raise HTTPException(404,'WINDOW_SESSION_NOT_OWNED')
        return {k:row[k] for k in ('id','launch_id','task_id','created_at')}

    @app.post('/api/ui/workspaces')
    async def open_workspace(body:OpenWorkspace,request:Request):
        control(request);owner=security.owner(request)
        with store.db() as db:
            db.execute('INSERT OR IGNORE INTO ui_window_workspaces VALUES(?,?,?,NULL,?)',
                ('ui-session-'+uuid4().hex,body.launch_id,owner,now()))
            row=db.execute('SELECT id,owner_id FROM ui_window_workspaces WHERE launch_id=?',(body.launch_id,)).fetchone()
        if row['owner_id']!=owner:raise HTTPException(404,'WINDOW_SESSION_NOT_OWNED')
        return read(row['id'],owner)

    @app.put('/api/ui/workspaces/{identifier}/task')
    async def bind_task(identifier:str,body:BindTask,request:Request):
        control(request);owner=security.owner(request);read(identifier,owner)
        if body.task_id is not None:
            security.owns(owner,body.task_id)
        with store.db() as db:
            db.execute('UPDATE ui_window_workspaces SET task_id=? WHERE id=? AND owner_id=?',(body.task_id,identifier,owner))
        return read(identifier,owner)
