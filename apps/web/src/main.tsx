import {DevelopmentPanel} from './components/DevelopmentPanel';
import {useEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {api,post,bootstrap,sendMessage,connectEvents,uid,type Model,type ResourceKind,type Projection,type Stage,type EventRow,type History} from './api';
import './prototype.css';
import './workbench.css';

import {Sidebar} from './components/Sidebar';
import {ModelGoal} from './components/ModelGoal';
import {StartChat} from './components/StartChat';
import {AgentChat} from './components/AgentChat';
import {ReviewPanel} from './components/ReviewPanel';
import {HistoryPage} from './components/HistoryPage';
import {stages,names,Icon,Tag,KV,Section} from './components/shared';
function App(){
  const [page,setPage]=useState('model'),[stage,setStage]=useState<Stage>('prior'),[models,setModels]=useState<Model[]>([]),[selected,setSelected]=useState(''),[goal,setGoal]=useState(''),[tasks,setTasks]=useState<any[]>([]),[state,setState]=useState<Projection|null>(null),[events,setEvents]=useState<EventRow[]>([]),[connection,setConnection]=useState('未连接'),[history,setHistory]=useState<History|null>(null),[config,setConfig]=useState<any>(null),[error,setError]=useState(''),[pending,setPending]=useState(false),[feedback,setFeedback]=useState<Record<Stage,string>>({prior:'',mapping:'',execution:''}),[rightOpen,setRightOpen]=useState(true),[notice,setNotice]=useState(''),[uploading,setUploading]=useState('');
  const [loadRevision,setLoadRevision]=useState(0),[researchGrant,setResearchGrant]=useState<any>(null);
  const taskId=state?.task.id;const lastTask=useRef<string|null>(null);
  const selectModel=(id:string)=>{setSelected(id);localStorage.setItem('dsh-ui-v05-model',id)};
  const updateModel=(model:Model)=>{setModels(old=>old.some(m=>m.model_id===model.model_id)?old.map(m=>m.model_id===model.model_id?model:m):[model,...old]);setState(old=>old?.binding.model_id===model.model_id?{...old,model_resources:model}:old)};
  const activeModel=page==='model'?models.find(m=>m.model_id===selected):state?.model_resources||models.find(m=>m.model_id===state?.binding.model_id);
  const chatState=page==='model'&&state?.binding.model_id!==selected?null:state;
  const resourcePanel=config?.development?<DevelopmentPanel key={(chatState?.task.id||selected)+'-'+loadRevision+'-'+events.filter(e=>e.kind==='ui.approval').length} task={chatState?.task.id} model={activeModel} onModel={updateModel} reviewGrant={researchGrant} closeReview={()=>setResearchGrant(null)} prepareSession={()=>void startResearch()}/>:null;
  const busy=pending||!!state?.messages.some(m=>['queued','enqueued','running'].includes(m.status));
  const guard=async(fn:()=>Promise<void>)=>{setError('');setPending(true);try{await fn()}catch(e){setError(e instanceof Error?e.message:'操作失败')}finally{setPending(false)}};
  const refresh=async(id:string)=>{const s=await api<Projection>('/api/ui/tasks/'+id);if(lastTask.current===id)setState(s);return s};
  async function resume(id:string){await guard(async()=>{lastTask.current=id;const s=await refresh(id);setStage(s.stages.prior.status!=='REVIEWED'?'prior':s.stages.mapping.status!=='REVIEWED'?'mapping':'execution');selectModel(s.binding.model_id);setGoal(s.binding.goal);setPage('agent');localStorage.setItem('dsh-ui-v05-task',id);historyReplace(id)})}
  function historyReplace(id:string){const u=new URL(location.href);u.searchParams.set('task',id);window.history.replaceState(null,'',u)}
  useEffect(()=>{void guard(async()=>{const b=await bootstrap();setConfig(b);const [m,t,h]=await Promise.all([api('/api/ui/models'),api('/api/ui/tasks'),api<History>('/api/ui/history')]);setModels(m.models);const saved=localStorage.getItem('dsh-ui-v05-model');selectModel(m.models.some((x:Model)=>x.model_id===saved)?saved!:m.models[0]?.model_id||'');setTasks(t.tasks);setHistory(h);const id=new URL(location.href).searchParams.get('task')||localStorage.getItem('dsh-ui-v05-task');if(id&&t.tasks.some((x:any)=>x.task_id===id)){await resume(id)}else if(id){localStorage.removeItem('dsh-ui-v05-task');const u=new URL(location.href);u.searchParams.delete('task');window.history.replaceState(null,'',u)}})},[]);
  useEffect(()=>{if(!taskId)return;setEvents([]);lastTask.current=taskId;let active=true;const close=connectEvents(taskId,rows=>{if(!active)return;setEvents(old=>{const map=new Map(old.map(r=>[r.id,r]));for(const r of rows)map.set(r.id,r);return [...map.values()].sort((a,b)=>a.id-b.id)});void refresh(taskId).catch(e=>setError(e.message))},setConnection);return()=>{active=false;close()}},[taskId]);
  useEffect(()=>{if(!taskId||!busy)return;const id=setInterval(()=>{void refresh(taskId).catch(e=>setError(e.message))},1600);return()=>clearInterval(id)},[taskId,busy]);
  const send=async(text:string)=>{if(!taskId)throw Error('请先创建任务');setError('');try{await sendMessage(taskId,text);await refresh(taskId)}catch(e){setError((e as Error).message);throw e}};
  const createTask=async(text:string)=>{
    if(!selected)throw Error('请先选择或导入 Fluent Case。');
    const r=await post('/api/ui/tasks',{request_id:uid(),model_id:selected,goal:text});
    lastTask.current=r.task.id;setEvents([]);
    const projection=await api<Projection>('/api/ui/tasks/'+r.task.id);setState(projection);
    setStage('prior');setPage('agent');setRightOpen(true);
    localStorage.setItem('dsh-ui-v05-task',r.task.id);historyReplace(r.task.id);
    setTasks((await api('/api/ui/tasks')).tasks);return r.task.id as string;
  };
  const startChat=async(text:string)=>{setPending(true);setError('');try{
    const id=await createTask(text);await sendMessage(id,text);await refresh(id);
  }catch(e){setError((e as Error).message);throw e}finally{setPending(false)}};
  const create=()=>{void startChat(goal).catch(()=>{})};
  const loadModel=()=>guard(async()=>{
    let id=state?.binding.model_id===selected?taskId:undefined;
    if(!id)id=await createTask(goal.trim()||'读取当前 Fluent 模型，核实模型条件与能力；不修改参数、不初始化、不求解。');
    setPage('agent');setRightOpen(true);
    const capability=await api('/api/ui/tasks/'+id+'/capability');
    if(capability.model)updateModel(capability.model);
    if(capability.model?.loaded){setNotice('当前任务模型已加载，请在右侧继续对话。');return}
    if(!capability.grants?.some((g:any)=>['R','RD'].includes(g.payload.level)&&['AWAITING_APPROVAL','APPROVED'].includes(g.status)))
      await post('/api/ui/tasks/'+id+'/capability/grants',{level:'R',operations:['connect','research','inspect','disconnect'],budget:{operations:100,seconds:600,iterations:0}});
    setNotice('已准备模型加载。请在下方核对 R 授权范围；批准后点击“连接专用 Fluent 会话”加载 Case。');
    setLoadRevision(v=>v+1);
  });
  const startResearch=()=>guard(async()=>{
    let id=state?.binding.model_id===selected?taskId:undefined;
    if(!id)id=await createTask(goal.trim()||'研发演示：调查本次35孔模型，在明确授权副本上自主开发、修改、读回与验证。');
    setPage('agent');setRightOpen(true);
    const grant=await post('/api/ui/tasks/'+id+'/capability/research-session');
    if(grant.status==='APPROVED')setNotice('同一资源的持久 R/D 授权仍有效，可跨 Task/Session 使用剩余额度。');
    else setResearchGrant(grant);
    setLoadRevision(v=>v+1);
  });
  const doReview=(decision:'accept'|'revise')=>guard(async()=>{if(!state||stage==='execution')return;const draft=state.stages[stage].draft;if(!draft)return;await post('/api/ui/tasks/'+state.task.id+'/reviews',{review_id:uid(),stage,draft_sha:draft.sha,decision,feedback:feedback[stage]});await refresh(state.task.id);if(decision==='accept')setStage(stage==='prior'?'mapping':'execution')});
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
      setNotice(`${kind==='case'?'Case 已导入':kind==='data'?'Data 已关联到新的模型资源版本':kind==='combustion_table'?'Fluent 燃烧表已关联到新的模型资源版本':'input.txt 已关联到新的模型资源版本'}，独立副本 SHA256 已记录。Fluent 尚未加载；关联与生效状态需通过 R 授权另行验证。`);
    }finally{setUploading('')}
  });
  function nav(s:string){if(s==='agent'&&!state){setError('请先选择模型并创建真实任务');setPage('model')}else setPage(s)}
  return <div className={rightOpen?'workbench':'workbench hide-right'}><div className="app" id="app"><Sidebar page={page} setPage={nav} taskCount={tasks.length}/><header className="top"><div className="breadcrumb">工作空间 <span>／</span><b>{page==='model'?'模型与研究目标':page==='agent'?'Agent 工作台':page==='monitor'?'运行监控':page==='results'?'结果与证据':'能力与证据'}</b></div><div className="topright"><span className="topstatus"><i/>{config?.credential_available?'在线模型已配置':'在线模型待配置'} · 独立候选</span><button className="squarebtn" aria-label="全屏显示" onClick={()=>guard(async()=>{if(document.fullscreenElement)await document.exitFullscreen();else await document.getElementById('app')!.requestFullscreen()})}><Icon name="full"/></button><button className="squarebtn" aria-label="切换审阅面板" onClick={()=>setRightOpen(!rightOpen)}><Icon name="panel"/></button><button className="btn dark sm" onClick={()=>{setPage('model');setGoal('');setError('');setNotice('');setState(null);lastTask.current=null;localStorage.removeItem('dsh-ui-v05-task');const u=new URL(location.href);u.searchParams.delete('task');window.history.replaceState(null,'',u)}}>＋ 新建任务</button></div></header><main className={'main '+(page==='agent'?'chat-main':'')}>
    {config?.offline_fixture&&<div className="note" role="status">离线 Fixture 研发实例：工具调用为机械集成测试；未调用真实模型或 Fluent。</div>}{error&&<div className="error-banner" role="alert">{error}<button onClick={()=>setError('')} aria-label="关闭提示">×</button></div>}
    {(notice||uploading)&&<div className="notice-banner" role="status">{uploading||notice}</div>}

    {page==='model'?<ModelGoal models={models} selected={selected} setSelected={selectModel} goal={goal} setGoal={setGoal} create={create} loadModel={loadModel} startResearch={startResearch} busy={pending} onImport={importFile} tasks={tasks} resume={id=>void resume(id)} development={config?.development} resourcePanel={resourcePanel}/>:page==='agent'&&state?<>{resourcePanel}<AgentChat state={state} stage={stage} setStage={setStage} events={events} connection={connection} send={send} busy={busy}/></>:page==='monitor'||page==='results'?<HistoryPage history={history} results={page==='results'}/>:<div className="main-inner"><h1 className="page-title">能力与证据索引</h1><Section title="真实运行边界"><KV label="Profile" value={config?.route.effective_profile}/><KV label="DSH 固定提交" value={config?.route.commit}/><KV label="代码身份" value={config?.route.ui_code_sha256}/><KV label="上下文" value={config?.native_compaction}/><KV label="Cloudyz 容量" value={config?.context_capacity}/><KV label="输出计量" value={config?.output_meter}/><KV label="P2.6" value={config?.P26}/><KV label="生产" value={config?.production}/></Section><div className="note below">P3/P4 隔离开发工具链继续保留。当前 UI Task 没有 AppContainer/Case 副本授权，不自动继承历史开发或写入额度。</div></div>}
  </main><aside aria-label="三阶段审阅面板" className={'right '+(rightOpen?'open':'')}>{state?<ReviewPanel state={state} stage={stage} feedback={feedback[stage]} setFeedback={text=>setFeedback(p=>({...p,[stage]:text}))} review={doReview} prepare={()=>void guard(async()=>{await post('/api/ui/tasks/'+taskId+'/plans');await refresh(taskId!)})} busy={busy}/>:<><div className="right-head"><strong>先验审阅 → 映射审阅 → 执行审批</strong></div><div className="right-body"><p>选择模型并启动完整研发会话后，在中间与 DSH 对话；阶段草案和执行审批在此审阅。</p><p>R/D 会话权限独立确认，E 求解需要合格计划及正式批准。</p></div></>}</aside></div></div>
}
createRoot(document.getElementById('root')!).render(<App/>);
