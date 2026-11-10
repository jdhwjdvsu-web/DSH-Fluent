import {resumeTask} from './executionVersions';
import {launchIdentity,workspaceKey} from './windowSession';
import {ArchiveHistory} from './components/ArchiveHistory';
import {currentJobStatus} from './executionStatus';
import {DevelopmentPanel} from './components/DevelopmentPanel';
import {ActivityStatus} from './components/ActivityStatus';
import {NativeRuntime} from './components/NativeRuntime';
import {SourceChanges} from './components/SourceChanges';
import {DemoReplay} from './components/DemoReplay';
import {useEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {AUTH_MESSAGE,authRequired,onAuthChange,uncertainResponse,api,ApiError,post,bootstrap,sendMessage,connectEvents,uid,type Model,type ResourceKind,type Projection,type Stage,type EventRow,type History} from './api';
import './prototype.css';
import './workbench.css';
import './stability.css';

import {Sidebar} from './components/Sidebar';
import {ModelGoal} from './components/ModelGoal';
import {StartChat} from './components/StartChat';
import {AgentChat} from './components/AgentChat';
import {ReviewPanel} from './components/ReviewPanel';
import {HistoryPage} from './components/HistoryPage';
import {stages,names,Icon,Tag,KV,Section} from './components/shared';
function App(){
  const [launch]=useState(()=>{const u=new URL(location.href);const id=launchIdentity(u);window.history.replaceState(null,'',u);return id});
  const windowKey=(name:string)=>workspaceKey(launch,name);
  const [workspaceId,setWorkspaceId]=useState('');const workspaceRef=useRef('');
  const bindings=useRef<Promise<unknown>>(Promise.resolve());
  const bindWindowTask=(id:string|null)=>{const next=bindings.current.catch(()=>{}).then(()=>{if(!workspaceRef.current)throw Error('工作会话尚未建立');return api('/api/ui/workspaces/'+workspaceRef.current+'/task',{method:'PUT',body:JSON.stringify({task_id:id})})});bindings.current=next;return next};
  const [archiveOpen,setArchiveOpen]=useState(false);
  const [page,setPage]=useState('model'),[stage,setStage]=useState<Stage>('prior'),[models,setModels]=useState<Model[]>([]),[selected,setSelected]=useState(''),[goal,setGoal]=useState(''),[tasks,setTasks]=useState<any[]>([]),[state,setState]=useState<Projection|null>(null),[events,setEvents]=useState<EventRow[]>([]),[connection,setConnection]=useState('未连接'),[history,setHistory]=useState<History|null>(null),[config,setConfig]=useState<any>(null),[error,setError]=useState(''),[pending,setPending]=useState(false),[feedback,setFeedback]=useState<Record<Stage,string>>({prior:'',mapping:'',execution:''}),[rightOpen,setRightOpen]=useState(()=>window.innerWidth>800),[notice,setNotice]=useState(''),[uploading,setUploading]=useState('');
  const [authExpired,setAuthExpired]=useState(authRequired);
  useEffect(()=>onAuthChange(setAuthExpired),[]);
  const [reconciling,setReconciling]=useState(''),[syncError,setSyncError]=useState('');
  const inFlight=useRef(new Map<string,Promise<Projection>>());
  const [loadRevision,setLoadRevision]=useState(0);
  const taskId=state?.task.id;const lastTask=useRef<string|null>(null);
  useEffect(()=>{if(authExpired){const id=taskId||new URL(location.href).searchParams.get('task');if(id)sessionStorage.setItem(windowKey('dsh-reauth-task'),id)}},[authExpired,taskId]);
  const clearContext=async()=>{await bindWindowTask(null); lastTask.current=null;setState(null);setReconciling('');setSyncError('');setEvents([]);setConnection('未连接');setStage('prior');setFeedback({prior:'',mapping:'',execution:''});setGoal('');setError('');setNotice('');sessionStorage.removeItem(windowKey('dsh-ui-v05-task'));const u=new URL(location.href);u.searchParams.delete('task');window.history.replaceState(null,'',u)};
  const selectModel=(id:string)=>{void guard(async()=>{if(id!==selected)await clearContext();setSelected(id);sessionStorage.setItem(windowKey('dsh-ui-v05-model'),id)})};
  const updateModel=(model:Model)=>{setModels(old=>old.some(m=>m.model_id===model.model_id)?old.map(m=>m.model_id===model.model_id?model:m):[model,...old]);setState(old=>old?.binding.model_id===model.model_id?{...old,model_resources:model}:old)};
  const activeModel=page==='model'?models.find(m=>m.model_id===selected):state?.model_resources||models.find(m=>m.model_id===state?.binding.model_id);
  const chatState=page==='model'&&state?.binding.model_id!==selected?null:state;
  const resourcePanel=config?.development?<DevelopmentPanel key={(chatState?.task.id||selected)+'-'+loadRevision} task={chatState?.task.id} model={activeModel} onModel={updateModel}/>:null;
  const busy=authExpired||pending||!!reconciling||!!state?.messages.some(m=>['queued','enqueued','running'].includes(m.status));
  const guard=async(fn:()=>Promise<void>)=>{setError('');setPending(true);try{await fn()}catch(e){if(e instanceof ApiError||!localStorage.getItem('dsh-receipt-'+lastTask.current))setError(e instanceof Error?e.message:'操作失败')}finally{setPending(false)}};
  const refresh=(id:string):Promise<Projection>=>{
    const existing=inFlight.current.get(id);if(existing)return existing;
    const request=api<Projection>('/api/ui/tasks/'+id+'?compact=true').then(s=>{if(lastTask.current===id){
      if(s.activity)s.activity={...s.activity,received_at:Date.now()};setState(s);setSyncError('');
      const legacy=sessionStorage.getItem('dsh-receipt-'+id);if(legacy&&!localStorage.getItem('dsh-receipt-'+id)){localStorage.setItem('dsh-receipt-'+id,legacy);sessionStorage.removeItem('dsh-receipt-'+id)}
      const raw=localStorage.getItem('dsh-receipt-'+id);if(raw){const p=JSON.parse(raw);const done=p.kind==='message'?s.messages.some(m=>m.id===p.id):s.stages[p.stage as Stage].review?.id===p.id;
        if(done){localStorage.removeItem('dsh-receipt-'+id);setReconciling('');setError('');setNotice('已核对：服务端已记录操作。')}else setReconciling('正在核对 · 操作回执尚未确认，请勿重复提交');}
    }return s}).catch(e=>{if(lastTask.current===id)setSyncError('连接中断 · 正在恢复任务状态，保留最近一次记录');throw e}).finally(()=>inFlight.current.delete(id));
    inFlight.current.set(id,request);return request;
  };
  async function resume(id:string){await guard(async()=>{await bindWindowTask(id);lastTask.current=id;setEvents([]);setReconciling('');const s=await refresh(id);setStage(s.stages.prior.status!=='REVIEWED'?'prior':s.stages.mapping.status!=='REVIEWED'?'mapping':'execution');setSelected(s.binding.model_id);sessionStorage.setItem(windowKey('dsh-ui-v05-model'),s.binding.model_id);setGoal(s.binding.goal);setPage('agent');sessionStorage.setItem(windowKey('dsh-ui-v05-task'),id);historyReplace(id)})}
  function historyReplace(id:string){const u=new URL(location.href);u.searchParams.delete('fresh');u.searchParams.set('task',id);window.history.replaceState(null,'',u)}
  useEffect(()=>{let cancelled=false,timer:ReturnType<typeof setTimeout>;const launcherReauthorized=new URLSearchParams(location.hash.slice(1)).has('access')||new URLSearchParams(location.hash.slice(1)).has('ticket');
    async function initialize(){setPending(true);try{const reauthorized=launcherReauthorized;const b=await bootstrap();setConfig(b);const ws=await post<{id:string;task_id:string|null}>('/api/ui/workspaces',{launch_id:launch});workspaceRef.current=ws.id;setWorkspaceId(ws.id);const [m,t,h]=await Promise.all([api('/api/ui/models'),api('/api/ui/tasks'),api<History>('/api/ui/history').then(async h=>{try{const a=await api<any>('/api/ui/archive');return {...h,jobs:a.jobs,source:a.source}}catch{return h}})]);setModels(m.models);const saved=sessionStorage.getItem(windowKey('dsh-ui-v05-model'));setSelected(m.models.some((x:Model)=>x.model_id===saved)?saved!:'' );setTasks(t.tasks);setHistory(h);const params=new URL(location.href).searchParams;const id=resumeTask(params,reauthorized,sessionStorage.getItem(windowKey('dsh-reauth-task')))||ws.task_id;if(!id){params.delete('fresh');params.delete('task');window.history.replaceState(null,'',location.pathname+'?'+params.toString());}if(id&&t.tasks.some((x:any)=>x.task_id===id)){await resume(id);sessionStorage.removeItem(windowKey('dsh-reauth-task'))}else if(id){sessionStorage.removeItem(windowKey('dsh-ui-v05-task'));const u=new URL(location.href);u.searchParams.delete('task');window.history.replaceState(null,'',u)};if(!cancelled){setSyncError('');setError('')}}catch(e){if(!cancelled){setSyncError('正在恢复连接 · 尚未取得服务端任务记录');setError(e instanceof ApiError?e.message:'');timer=setTimeout(initialize,3000)}}finally{if(!cancelled)setPending(false)}}
    void initialize();return()=>{cancelled=true;clearTimeout(timer)};
  },[]);
  useEffect(()=>{if(!taskId)return;setEvents([]);lastTask.current=taskId;let active=true;const close=connectEvents(taskId,rows=>{if(!active)return;setEvents(old=>{const map=new Map(old.map(r=>[r.id,r]));for(const r of rows)map.set(r.id,r);return [...map.values()].sort((a,b)=>a.id-b.id)});void refresh(taskId).catch(()=>{})},setConnection);return()=>{active=false;close()}},[taskId]);
  useEffect(()=>{if(!taskId)return;const id=setInterval(()=>{void refresh(taskId).catch(()=>{})},1600);return()=>clearInterval(id)},[taskId]);
  async function mutateTracked(id:string,record:any,action:()=>Promise<any>){
    const key='dsh-receipt-'+id;if(localStorage.getItem(key))throw Error('正在核对上次操作，请等待服务端回执。');
    localStorage.setItem(key,JSON.stringify(record));setReconciling('正在提交 · 等待服务端回执');
    try{await action();localStorage.removeItem(key);if(lastTask.current===id)setReconciling('');await refresh(id)}catch(e){
      // A concurrent projection can confirm the receipt before the POST times out.
      if(!localStorage.getItem(key)&&!(e instanceof ApiError&&e.status<500))return;
      if(!uncertainResponse(e)){localStorage.removeItem(key);setReconciling('');throw e}
      if(lastTask.current===id)setReconciling('正在核对 · 请求响应中断，尚不能确定操作结果');void refresh(id).catch(()=>{});throw e;
    }
  }
  const send=async(text:string)=>{if(!taskId)throw Error('请先创建任务');setError('');const id='p1-message-'+uid();try{await mutateTracked(taskId,{kind:'message',id,text},()=>sendMessage(taskId,text,id))}catch(e){if(e instanceof ApiError)setError(e.message);throw e}};
  const newTask=()=>{void guard(async()=>{await clearContext();setPage('model');setNotice('已打开空白任务。历史任务和正在运行的计算已保留。')})};
  const createTask=async(text:string)=>{
    if(!selected)throw Error('请先选择或导入 Fluent Case。');
    const r=await post('/api/ui/tasks',{request_id:uid(),model_id:selected,goal:text});
    await bindWindowTask(r.task.id);lastTask.current=r.task.id;setEvents([]);
    const projection=await api<Projection>('/api/ui/tasks/'+r.task.id+'?compact=true');setState(projection);
    setStage('prior');setGoal(text);setPage('agent');setRightOpen(true);
    sessionStorage.setItem(windowKey('dsh-ui-v05-task'),r.task.id);historyReplace(r.task.id);
    setTasks((await api('/api/ui/tasks')).tasks);return r.task.id as string;
  };
  const startChat=async(text:string)=>{setPending(true);setError('');try{
    let id=taskId;
    if(id&&state?.binding.model_id===selected&&!state.messages.length&&!state.stages.prior.draft){await post('/api/ui/tasks/'+id+'/goal',{goal:text})}
    else{id=await createTask(text)}
    setGoal(text);setPage('agent');const messageId='p1-message-'+uid();await mutateTracked(id!,{kind:'message',id:messageId,text},()=>sendMessage(id!,text,messageId));
  }catch(e){setError((e as Error).message);throw e}finally{setPending(false)}};
  const create=()=>{void startChat(goal).catch(()=>{})};
  const loadModel=()=>guard(async()=>{
    let id=state?.binding.model_id===selected?taskId:undefined;
    if(!id)id=await createTask(goal.trim()||'读取当前 Fluent 模型，核实模型条件与能力；不修改参数、不初始化、不求解。');
    setPage('model');setRightOpen(true);
    const capability=await api('/api/ui/tasks/'+id+'/capability');
    if(capability.model)updateModel(capability.model);
    if(capability.native?.task===id&&capability.native?.connection==='CONNECTED'){setNotice('当前任务模型已加载。填写目标后进入对话，DSH 将开始先验分析。');return}
    await post('/api/ui/tasks/'+id+'/capability/connect');
    setNotice('Fluent 已连接实验副本，可继续读取与分析。');setLoadRevision(v=>v+1);
  });
  const startResearch=()=>{if(goal.trim())void startChat(goal).catch(()=>{});else void loadModel()};
  const review=async(which:Stage,decision:'accept'|'revise',text:string)=>{await guard(async()=>{if(!taskId)throw Error('任务不存在');const draft=state!.stages[which].draft;if(!draft)throw Error('方案尚未就绪');const requestId=uid();await mutateTracked(taskId,{kind:'review',id:requestId,stage:which,draft_sha:draft.sha},()=>post('/api/ui/tasks/'+taskId+'/reviews/'+which,{request_id:requestId,draft_sha:draft.sha,decision,feedback:text}))})};
  useEffect(()=>{if(!state)return;const awaiting=stages.find(s=>state.stages[s].status==='AWAITING_REVIEW');if(awaiting)setStage(awaiting)},[state?.stages.prior.status,state?.stages.mapping.status,state?.stages.execution.status,state?.stages.prior.draft?.sha,state?.stages.mapping.draft?.sha,state?.stages.execution.draft?.sha]);
  const importFile=(file:File,kind:ResourceKind,attach?:string)=>guard(async()=>{
    setNotice('');const suffix={case:'.cas.h5',data:'.dat.h5',input:'.txt',combustion_table:'.pdf'}[kind];
    if(!file.name.toLowerCase().endsWith(suffix))throw Error(`选择的文件 ${file.name} 与入口不符：此入口只接受 ${suffix}。Case、Data 和 input.txt 请分别导入。`);
    const max=kind==='input'?8:kind==='combustion_table'?128:512;if(file.size>max*1024*1024)throw Error(`${file.name} 超过 ${max} MiB 上传上限，本次未上传。`);
    if(!file.size)throw Error('不能导入空文件，请重新选择。');
    if(kind!=='case'&&!attach)throw Error('请先选择要关联的 Case。');
    setUploading(`正在上传 ${file.name}，并保存独立副本、计算 SHA256…`);
    try{
      const query=new URLSearchParams({filename:file.name,kind});if(attach)query.set('model_id',attach);
      const r=await api('/api/ui/import?'+query,{method:'POST',headers:{'content-type':'application/octet-stream'},body:file});
      const m=await api('/api/ui/models');setModels(m.models);selectModel(r.model.model_id);
      setNotice(`${kind==='case'?'Case 已导入':kind==='data'?'Data 已关联到新的模型资源版本':kind==='combustion_table'?'Fluent 燃烧表已关联到新的模型资源版本':'input.txt 已关联到新的模型资源版本'}，独立副本 SHA256 已记录。Fluent 尚未加载；关联与生效状态需通过原生读取验证。`);
    }finally{setUploading('')}
  });
  function nav(s:string){setPage(s)}
  return <div className={rightOpen?'workbench':'workbench hide-right'}><div className="app" id="app"><Sidebar page={page} setPage={nav} taskCount={state?1:0}/><header className="top"><div className="breadcrumb">工作空间 <span>／</span><b>{page==='model'?'模型与研究目标':page==='agent'?'Agent 工作台':page==='monitor'?'运行监控':page==='results'?'结果与证据':'能力与证据'}</b></div><div className="topright"><small data-testid="workspace-session" title={workspaceId}>工作会话 {workspaceId?workspaceId.slice(-8):'连接中'}</small><button className="btn sm" onClick={()=>setArchiveOpen(!archiveOpen)}>历史记录</button><span className="topstatus"><i/>{config?.credential_available?'在线模型已配置':'在线模型待配置'} · 科研平台</span><button className="squarebtn" aria-label="全屏显示" onClick={()=>guard(async()=>{if(document.fullscreenElement)await document.exitFullscreen();else await document.getElementById('app')!.requestFullscreen()})}><Icon name="full"/></button><button className="squarebtn" aria-label="切换审阅面板" onClick={()=>setRightOpen(!rightOpen)}><Icon name="panel"/></button><button className="btn dark sm" aria-label="新建任务" disabled={pending} onClick={newTask}>＋ 新建任务</button></div></header><main className={'main '+(page==='agent'?'chat-main':'')}>{archiveOpen&&<ArchiveHistory tasks={tasks} resume={id=>{setArchiveOpen(false);void resume(id)}} close={()=>setArchiveOpen(false)}/>}
    {authExpired&&<div className="sync-banner" role="alert"><strong>{AUTH_MESSAGE}</strong><p>已暂停变更操作，现有任务与待核对回执保留。重新授权后恢复原任务，只读取状态，不重复提交。</p>{taskId&&<code>恢复任务：{taskId}</code>}<button className="btn sm" onClick={()=>void bootstrap().then(b=>{setConfig(b);setError('');return taskId?refresh(taskId).then(()=>{sessionStorage.removeItem(windowKey('dsh-reauth-task'))}):undefined}).catch(()=>{})}>重新读取授权与任务</button></div>}{config?.offline_fixture&&<div className="note" role="status">离线 Fixture 研发实例：工具调用为机械集成测试；未调用真实模型或 Fluent。</div>}{error&&!authExpired&&<div className="error-banner" role="alert">{error}<button onClick={()=>setError('')} aria-label="关闭提示">×</button></div>}
    {(notice||uploading)&&<div className="notice-banner" role="status">{uploading||notice}</div>}
    {(syncError||reconciling)&&<div className="sync-banner" role="status">{reconciling||syncError}<button className="btn sm" onClick={()=>taskId&&void refresh(taskId).catch(()=>{})}>核对状态</button></div>}

    {page==='model'?<ModelGoal models={models} selected={selected} setSelected={selectModel} goal={goal} setGoal={setGoal} create={create} loadModel={loadModel} startResearch={startResearch} busy={busy} onImport={importFile} tasks={tasks} resume={id=>void resume(id)} development={config?.development} resourcePanel={resourcePanel}/>:page==='results'?<HistoryPage state={state} history={history} results={true}/>:page==='evidence'?<div className="main-inner"><h1 className="page-title">能力与证据索引</h1><Section title="真实运行边界"><KV label="Profile" value={config?.route.effective_profile}/><KV label="DSH 固定提交" value={config?.route.commit}/><KV label="代码身份" value={config?.route.ui_code_sha256}/><KV label="上下文" value={config?.native_compaction}/><KV label="Cloudyz 容量" value={config?.context_capacity}/><KV label="输出计量" value={config?.output_meter}/><KV label="P2.6" value={config?.P26}/><KV label="生产" value={config?.production}/></Section><div className="note below">P3/P4 隔离开发工具链继续保留。计算使用独立实验副本并保留原生验证与预算。</div></div>:null}
  {!state&&page==='agent'&&<StartChat model={models.find(m=>m.model_id===selected)} busy={busy} send={startChat}/>}
  {state&&<div className="persistent-page agent-page" hidden={page!=='agent'}><AgentChat key={state.task.id} state={state} stage={stage} setStage={setStage} events={events} connection={syncError?'连接中断':connection} send={send} busy={busy} onReview={review}/></div>}<div className="persistent-page" hidden={page!=='monitor'}><HistoryPage key={taskId||'empty'} state={state} history={history} results={false}/></div>
  </main><aside aria-label="三阶段审阅面板" className={'right '+(rightOpen?'open':'')}>{state?<><div className="status-sidebar"><div className="sidebar-heading"><span>任务状态</span><span className="tag">当前 Task</span></div><ActivityStatus activity={state.activity} connected={!syncError&&connection==='实时事件已连接'}/><dl className="status-facts"><div><dt>模型</dt><dd>{state.binding.model.name}</dd></div><div><dt>Fluent</dt><dd>{state.capability?.native?.connection||'尚未连接'}</dd></div><div><dt>浏览器连接</dt><dd>{syncError?'正在恢复':connection}</dd></div><div><dt>{state.current_execution_version?'本版作业':'任务作业'}</dt><dd title={currentJobStatus(state).error}>{currentJobStatus(state).label}<br/><small>{currentJobStatus(state).detail}</small></dd></div></dl><details><summary>任务与模型身份</summary><p className="identity-text">{state.task.id}<br/>{state.task.session_id}<br/>Case {state.binding.model.case_sha256}</p></details></div>{state.current_execution_version&&<div className="notice-banner">当前执行版本 {typeof state.current_execution_version==='string'?state.current_execution_version:state.current_execution_version.number} · 旧审批与计算记录保留，以下审阅针对最新草案。</div>}<ReviewPanel key={state.task.id+stage+state.stages[stage].draft?.sha} state={state} stage={stage} onReview={review} busy={busy}/><details className="runtime-details"><summary>原生工具与研发记录</summary><NativeRuntime task={state.task.id} busy={busy}/><SourceChanges task={state.task.id}/></details></>:<><div className="right-head"><strong>研究方案与执行证据</strong></div><div className="right-body"><p>选择模型并启动完整研发会话后，在中间与 DSH 对话；研究方案和执行证据在此显示。</p><p>DSH 自主调用 Fluent；计算遵守参数校验、Gate 和预算。</p></div></>}</aside></div></div>
}
createRoot(document.getElementById('root')!).render(new URLSearchParams(location.search).has('demo')?<DemoReplay/>:<App/>);

