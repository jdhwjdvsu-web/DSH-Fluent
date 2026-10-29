import {useEffect,useState} from 'react';
import type {AgentActivity} from '../api';

const labels:Record<string,string>={thinking:'正在思考',tool_running:'正在调用工具',tool_executing:'正在调用工具',waiting_fluent:'等待 Fluent',waiting:'等待后端',recovering:'正在恢复',disconnected:'连接中断',idle:'等待你的输入',completed:'本轮对话已完成',failed:'本轮调用失败',awaiting_review:'等待科研审阅',unknown:'活动状态待核对'};
export function activityView(activity:AgentActivity|undefined,connected:boolean,now:number){
 const rawState=activity?.state?.toLowerCase()||'unknown';
 const state=rawState==='waiting'&&['CREATED','RUNNING'].includes(activity?.job_state?.toUpperCase()||'')?'waiting_fluent':rawState;
 const observed=activity?.received_at??Date.parse(activity?.server_time||'');
 const stale=activity?.stale||!Number.isFinite(observed)||now-observed>15000;
 const live=connected&&!stale;
 const base=activity?.elapsed_seconds;
 const elapsed=typeof base==='number'?Math.max(0,Math.floor(base+(live?(now-observed)/1000:0))):null;
 return {label:!connected?'连接中断 · 正在恢复':stale?'活动状态待核对':labels[state]||state,animate:live&&['thinking','tool_running','tool_executing','waiting_fluent'].includes(state),elapsed:Number.isFinite(elapsed)?elapsed:null};
}
export function ActivityStatus({activity,connected=true,compact=false}:{activity?:AgentActivity;connected?:boolean;compact?:boolean}){
 const [now,setNow]=useState(Date.now());
 useEffect(()=>{const timer=setInterval(()=>setNow(Date.now()),1000);return()=>clearInterval(timer)},[]);
 const view=activityView(activity,connected,now);
 return <div className={'activity-status '+(compact?'compact':'')} data-testid="activity-status"><span className={'activity-dot '+(view.animate?'breathing':'')}/><div><strong role="status">{view.label}</strong>{!compact&&<small>{activity?.tool_name||activity?.error?.code||activity?.recovery||activity?.detail||'依据服务端事件与心跳同步'}</small>}</div>{view.elapsed!==null&&<time>{Math.floor(view.elapsed!/60)}:{String(view.elapsed!%60).padStart(2,'0')}</time>}</div>;
}
