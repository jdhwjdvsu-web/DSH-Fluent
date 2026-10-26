"""Offline transport/Platform tests; synthetic objects never claim Fluent PASS."""
import contextlib
import io
import json
from types import SimpleNamespace as NS
import pytest
from test_m3_report_platform_contract import platform,prepare,invoke,approve
from test_m3_report_fidelity import owned,identity
from dsh_simulation_agent.capability_unlock import native


def test_collector_runs_fixed_read_body_and_preserves_error(owned,monkeypatch,tmp_path):
    model={'model_setup':{'injection':[{'injection_thread':'wall-liner','extraction_thread':'wall-liner-cold'}]}}
    def unavailable():raise RuntimeError('OFFLINE_FIELD_UNAVAILABLE')
    solver=NS(settings=NS(setup=NS(boundary_conditions=NS(perforated_wall=NS(get_state=lambda:model)))),
        fields=NS(field_data=NS(scalar_fields=unavailable,surfaces=lambda:{'wall-liner':{'surface_id':[3]}})))
    async def call(endpoint,op,args,**kwargs):
        if op=='session_status':return identity()
        assert op=='run_code'
        stream=io.StringIO()
        with contextlib.redirect_stdout(stream):exec(compile(args['code'],'OFFLINE_COLLECTOR','exec'),{'solver':solver})
        return {'status':'ok','stdout':stream.getvalue()}
    monkeypatch.setattr(native,'call',call)
    owned.gateway.generation=['fixture-epoch',1,1]
    case=tmp_path/'case';case.write_bytes(b'OFFLINE_ONLY')
    result=owned.marking_inspect(resources={'case':case},code_identity='c'*64,grant_id='OFFLINE')
    assert result['qualified'] is False and result['face_id_association']=='UNKNOWN'
    assert result['observations']['errors'][0]['message']=='OFFLINE_FIELD_UNAVAILABLE'
    assert result['receipt_sha256'] in owned.marking_observations
    raw=json.loads(native.Path(result['raw_path']).read_text())
    assert raw['mutates_model'] is False
    assert result['binding']['resource_sha256']['case']==native.sha(case)
    with pytest.raises(ValueError,match='PHASE'):owned.marking_inspect(resources={},code_identity='c'*64,grant_id='OFFLINE',phase='execute')


def test_collector_tool_enforces_real_grants_and_rejects_arbitrary_inputs(platform,monkeypatch):
    app,task,c=platform;calls=[]
    monkeypatch.setattr(c.native,'marking_inspect',lambda **kw:calls.append(kw) or {'qualified':False})
    g=prepare(c,task,['research'],budget=1);args={'grant':g['id'],'phase':'metadata'}
    assert not invoke(app,task,'fluent_native_marking_inspect',args)['ok'] and not calls
    approve(c,task,g)
    assert not invoke(app,task,'fluent_native_marking_inspect',{**args,'code':'anything'})['ok']
    assert not invoke(app,task,'fluent_native_marking_inspect',args,session='FOREIGN')['ok']
    result=invoke(app,task,'fluent_native_marking_inspect',args)
    assert result['ok'] and not result['data']['qualified'] and len(calls)==1
    assert calls[0]['resources']==c.resources(task['id']) and calls[0]['code_identity']==c.code_identity()
    assert invoke(app,task,'fluent_native_marking_inspect',args)['ok'] and len(calls)==1
    assert not invoke(app,task,'fluent_native_marking_inspect',args,key='overbudget')['ok']


def test_wrong_scope_never_calls_collector(platform,monkeypatch):
    app,task,c=platform
    monkeypatch.setattr(c.native,'marking_inspect',lambda **kw:pytest.fail('scope bypass'))
    g=prepare(c,task,['inspect']);approve(c,task,g)
    result=invoke(app,task,'fluent_native_marking_inspect',{'grant':g['id'],'phase':'metadata'})
    assert not result['ok'] and 'OPERATION_NOT_APPROVED' in result['error']['message']


@pytest.mark.parametrize('available',[True,False])
def test_surface_collection_public_request_shapes_do_not_invent_face_ids(owned,monkeypatch,tmp_path,available):
    import numpy as np
    from ansys.fluent.core.fields.field_data_interfaces import SurfaceFieldDataRequest,ScalarFieldDataRequest
    model={'model_setup':{'injection':[{'injection_thread':'wall-liner','extraction_thread':'wall-liner-cold'}]}}
    def query(request):
        wall=request.surfaces[0]
        if isinstance(request,ScalarFieldDataRequest):
            assert request.node_value is False and request.boundary_value is True
            return {wall:np.array([1 if wall=='wall-liner' else -1])}
        assert isinstance(request,SurfaceFieldDataRequest)
        return {wall:NS(vertices=np.array([[0.,0,0],[1.,0,0],[0,1.,0]]),connectivity=[np.array([0,1,2])],
            face_normals=np.array([[0,0,1.]]),face_centroids=np.array([[1/3,1/3,0]]))}
    fd=NS(scalar_fields=lambda:({'tagged-face':{'display_name':'Tagged Face'}} if available else ['x-coordinate','y-coordinate']),is_data_valid=lambda:available,
        surfaces=lambda:({w:{'surface_id':[i+3]} for i,w in enumerate(['wall-liner','wall-liner-cold'])} if available else ['wall-liner','wall-liner-cold']),get_field_data=query)
    solver=NS(settings=NS(setup=NS(boundary_conditions=NS(perforated_wall=NS(get_state=lambda:model))),file=NS(export=NS(ascii=NS(quantities=NS(allowed_values=lambda:['tagged-face']),is_active=lambda:True)))),fields=NS(field_data=fd))
    async def call(endpoint,op,args,**kw):
        if op=='session_status':return identity()
        out=io.StringIO()
        with contextlib.redirect_stdout(out):exec(compile(args['code'],'OFFLINE_PUBLIC_API','exec'),{'solver':solver})
        return {'status':'ok','stdout':out.getvalue()}
    monkeypatch.setattr(native,'call',call);owned.gateway.generation=['fixture-epoch',1,1]
    case=tmp_path/'case';case.write_bytes(b'OFFLINE_ONLY')
    result=owned.marking_inspect(resources={'case':case},code_identity='c'*64,grant_id='FIXTURE',phase='surface')
    assert not result['qualified']
    assert result['observations']['surface_samples']['wall-liner']['unique_values']==([1] if available else [])
    assert result['observations']['surface_samples']['wall-liner-cold']['unique_values']==([-1] if available else [])
    assert result['observations']['catalog_shape']==('dict' if available else 'list')
    assert result['observations']['export_tag_quantities']==['tagged-face'] and result['observations']['export_executed'] is False
    assert all(r['face_id_association']=='UNKNOWN_NOT_ARRAY_INDEX' for r in result['observations']['surface_samples'].values())


@pytest.mark.parametrize('available',[True,False])
def test_official_ascii_observation_export_is_fixed_and_never_qualification(owned,monkeypatch,tmp_path,available):
    model={'model_setup':{'injection':[{'injection_thread':'wall-liner','extraction_thread':'wall-liner-cold'}]}}
    calls=[]
    class Export:
        quantities=NS(allowed_values=lambda:['tagged-face'] if available else [])
        def is_active(self):return True
        def __call__(self,**kwargs):
            calls.append(kwargs)
            assert kwargs['quantities']==['tagged-face'] and kwargs['location']=='cell-center'
            assert kwargs['delimiter']=='comma' and len(kwargs['surface_name_list'])==1
            path=native.Path(kwargs['file_name'])
            assert path.resolve().is_relative_to(owned.gateway.evidence.resolve()) and not path.exists()
            path.write_text('row,x,y,z,tagged-face\n1,0,0,0,1\n',encoding='ascii')
    fd=NS(scalar_fields=lambda:[],surfaces=lambda:{},is_data_valid=lambda:False)
    solver=NS(settings=NS(setup=NS(boundary_conditions=NS(perforated_wall=NS(get_state=lambda:model))),
        file=NS(export=NS(ascii=Export()))),fields=NS(field_data=fd))
    async def call(endpoint,op,args,**kw):
        if op=='session_status':return identity()
        out=io.StringIO()
        with contextlib.redirect_stdout(out):exec(compile(args['code'],'OFFLINE_ASCII_OBSERVATION','exec'),{'solver':solver})
        return {'status':'ok','stdout':out.getvalue()}
    monkeypatch.setattr(native,'call',call);owned.gateway.generation=['fixture-epoch',1,1]
    case=tmp_path/'case';case.write_bytes(b'OFFLINE_ONLY')
    if not available:
        with pytest.raises(Exception,match='NATIVE_TAG_EXPORT_UNAVAILABLE'):
            owned.marking_inspect(resources={'case':case},code_identity='c'*64,grant_id='FIXTURE',phase='tag_export')
        assert not calls
        return
    result=owned.marking_inspect(resources={'case':case},code_identity='c'*64,grant_id='FIXTURE',phase='tag_export')
    assert len(calls)==2 and not result['qualified'] and result['model_modified'] is False
    assert result['observations']['export_executed'] is True
    assert all(v['native_face_identity']=='UNKNOWN' and len(v['sha256'])==64 for v in result['export_artifacts'].values())
    assert native.sha(case)==result['binding']['resource_sha256']['case']
