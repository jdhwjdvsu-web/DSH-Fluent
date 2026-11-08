"""Window identity/auth contracts; no Fluent, Job or scientific approval."""
from uuid import uuid4
from test_development_upload import dev,upload,create


def open_window(c,h,launch=None):
    return c.post('/api/ui/workspaces',headers=h,json={'launch_id':launch or uuid4().hex})


def test_new_windows_blank_refresh_persistent_and_bindings_independent(dev):
    app,c,h=dev;model=upload(c,h).json()['model'];task=create(c,h,model['model_id'])
    launch=uuid4().hex;a=open_window(c,h,launch).json();b=open_window(c,h).json()
    assert a['id']!=b['id'] and a['task_id'] is b['task_id'] is None
    assert c.put('/api/ui/workspaces/'+a['id']+'/task',headers=h,json={'task_id':task['id']}).status_code==200
    assert open_window(c,h,launch).json()['task_id']==task['id']
    assert open_window(c,h,b['launch_id']).json()['task_id'] is None
    assert c.get('/api/ui/tasks/'+task['id']).status_code==200
    assert c.put('/api/ui/workspaces/'+b['id']+'/task',headers=h,json={'task_id':task['id']}).status_code==200
    c.put('/api/ui/workspaces/'+b['id']+'/task',headers=h,json={'task_id':None})
    assert open_window(c,h,launch).json()['task_id']==task['id']


def test_window_ticket_preserves_existing_auth_but_explicit_reauth_rotates(dev):
    app,c,h=dev;security=app.state.security
    token=c.cookies.get(security.cookie);csrf=c.get('/api/ui/bootstrap').json()['human_control']
    ticket=security.issue(preserve_current=True)
    assert c.post('/api/ui/authorize',headers={'origin':h['origin']},json={'ticket':ticket}).status_code==200
    assert c.cookies.get(security.cookie)==token
    assert c.get('/api/ui/bootstrap').json()['human_control']==csrf
    assert c.post('/api/ui/authorize',headers={'origin':h['origin']},json={'ticket':ticket}).status_code==403
    ticket=security.issue()
    c.post('/api/ui/authorize',headers={'origin':h['origin']},json={'ticket':ticket})
    assert c.get('/api/ui/bootstrap').json()['human_control']!=csrf


def test_other_owner_cannot_claim_or_bind_window(dev):
    app,c,h=dev;a=open_window(c,h).json()
    ticket=app.state.security.issue(owner=uuid4().hex)
    c.post('/api/ui/authorize',headers={'origin':h['origin']},json={'ticket':ticket})
    h={**h,'x-ui-human-control':c.get('/api/ui/bootstrap').json()['human_control']}
    assert open_window(c,h,a['launch_id']).status_code==404
    assert c.put('/api/ui/workspaces/'+a['id']+'/task',headers=h,json={'task_id':None}).status_code==404


def test_invalid_launch_id_and_unowned_task_rejected(dev):
    app,c,h=dev
    assert open_window(c,h,'../../old').status_code==422
    a=open_window(c,h).json()
    assert c.put('/api/ui/workspaces/'+a['id']+'/task',headers=h,json={'task_id':'p1-task-'+uuid4().hex}).status_code==404


def test_archive_is_explicit_read_only_and_owner_scoped(dev):
    import json
    app,c,h=dev
    assert c.get('/api/ui/archive').json()['source']=='NO_ARCHIVED_HISTORY'
    owner=app.state.security.decode(c.cookies.get(app.state.security.cookie))['owner']
    folder=app.state.catalog.workspace/'history-archive';folder.mkdir()
    value={'owner_id':owner,'read_only':True,'source':'OFFLINE_ARCHIVE_FIXTURE','records':[],'jobs':[],'reports':[]}
    (folder/'index.json').write_text(json.dumps(value))
    assert c.get('/api/ui/archive').json()['read_only'] is True
    assert c.get('/api/ui/archive/report/not-a-report').status_code==404
    ticket=app.state.security.issue(owner=uuid4().hex)
    c.post('/api/ui/authorize',headers={'origin':h['origin']},json={'ticket':ticket})
    assert c.get('/api/ui/archive').status_code==404
