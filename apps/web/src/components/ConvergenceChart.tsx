import {useMemo,useState} from 'react';
import {downsample,pointsForKind,seriesFor,type MonitorPoint} from '../monitor';
const colors=['#357c99','#bd7741','#53866b','#8a72a9','#bb6578','#648c9c','#9b913a'];
const format=(n:number)=>Math.abs(n)<.001||Math.abs(n)>=1e5?n.toExponential(2):Number(n.toPrecision(6)).toString();
export function ConvergenceChart({points}:{points:MonitorPoint[]}){
 const [kind,setKind]=useState<'residuals'|'temperatures'>('residuals'),[hidden,setHidden]=useState<string[]>([]),[hover,setHover]=useState<number|null>(null);
 const metricPoints=useMemo(()=>pointsForKind(points,kind),[points,kind]);
 const keys=useMemo(()=>[...new Set(metricPoints.flatMap(p=>Object.keys(p[kind]||{})))],[metricPoints,kind]);
 const all=useMemo(()=>keys.map((key,i)=>({key,color:colors[i%colors.length],samples:seriesFor(metricPoints,kind,key),sampled:downsample(seriesFor(metricPoints,kind,key))})),[metricPoints,keys,kind]);
 const visible=all.filter(s=>!hidden.includes(s.key));
 const values=useMemo(()=>all.filter(s=>!hidden.includes(s.key)).flatMap(s=>s.samples.flatMap(p=>p.y===null?[]:[kind==='residuals'?Math.log10(p.y):p.y])),[all,hidden,kind]);
 const [xmin,xmax]=useMemo(()=>metricPoints.reduce(([lo,hi],p)=>[Math.min(lo,p.iteration),Math.max(hi,p.iteration)],[Infinity,-Infinity]),[metricPoints]);
 const [lo,hi]=useMemo(()=>values.length?values.reduce(([lo,hi],v)=>[Math.min(lo,v),Math.max(hi,v)],[Infinity,-Infinity]):[0,1],[values]);const pad=(hi-lo||1)*.08,ymin=lo-pad,ymax=hi+pad;
 const width=900,height=310,left=68,right=20,top=20,bottom=42;
 const x=(n:number)=>left+(n-xmin)/(xmax-xmin||1)*(width-left-right),y=(n:number)=>height-bottom-(n-ymin)/(ymax-ymin)*(height-top-bottom);
 const nearest=hover===null?null:metricPoints.reduce<MonitorPoint|null>((best,p)=>!best||Math.abs(p.iteration-hover)<Math.abs(best.iteration-hover)?p:best,null);
 function path(samples:ReturnType<typeof seriesFor>){let pen=false;return samples.map(p=>{if(p.y===null){pen=false;return ''}const command=pen?'L':'M';pen=true;return `${command}${x(p.x).toFixed(2)},${y(kind==='residuals'?Math.log10(p.y):p.y).toFixed(2)}`}).join(' ')}
 return <section className="chart-card" aria-label="真实求解曲线"><div className="chart-toolbar"><div><strong>求解趋势</strong><small>{kind==='residuals'?'残差 · 对数坐标':'温度监测 · 原始报告单位'} · 随实际数据自动更新</small></div><div className="segmented" aria-label="曲线类型"><button aria-pressed={kind==='residuals'} onClick={()=>{setKind('residuals');setHidden([]);setHover(null)}}>残差收敛</button><button aria-pressed={kind==='temperatures'} onClick={()=>{setKind('temperatures');setHidden([]);setHover(null)}}>温度监测</button></div></div>
 {!values.length?<div className="chart-empty"><span>⌁</span><strong>{keys.length?'请选择要显示的曲线':'尚无'+(kind==='residuals'?'真实残差':'温度监测')+'数据'}</strong><p>{kind==='temperatures'?'仅在 Fluent 返回真实温度监测值后绘制。':'历史数据由当前任务恢复；求解段返回后更新。'}不会生成示例曲线。</p></div>:<div className="chart-surface"><svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={kind==='residuals'?'真实残差随迭代变化的收敛曲线':'真实温度随迭代变化的监测曲线'} onPointerLeave={()=>setHover(null)} onPointerMove={e=>{const rect=e.currentTarget.getBoundingClientRect();const px=(e.clientX-rect.left)/rect.width*width;setHover(xmin+Math.max(0,Math.min(1,(px-left)/(width-left-right)))*(xmax-xmin))}}>
 <title>当前 Job 的真实历史样本，悬停或使用下方迭代滑块查看数值</title>
 {Array.from({length:5},(_,i)=>{const v=ymin+i*(ymax-ymin)/4;return <g key={i}><line className="chart-grid" x1={left} x2={width-right} y1={y(v)} y2={y(v)}/><text x={left-10} y={y(v)+4} textAnchor="end">{kind==='residuals'?format(10**v):format(v)}</text></g>})}
 {Array.from({length:6},(_,i)=>{const v=xmin+i*(xmax-xmin)/5;return <text key={i} x={x(v)} y={height-20} textAnchor="middle">{Number(v.toFixed(0))}</text>})}<text x={width-right} y={height-3} textAnchor="end">原生迭代编号</text>
 {visible.map(s=><g key={s.key}><path d={path(s.sampled)} fill="none" stroke={s.color} strokeWidth="1.8" vectorEffect="non-scaling-stroke"/>{s.samples.filter(p=>p.y!==null).length===1&&s.samples.filter(p=>p.y!==null).map(p=><circle key={p.point.id} cx={x(p.x)} cy={y(kind==='residuals'?Math.log10(p.y!):p.y!)} r="3" fill={s.color}/>)}</g>)}
 {nearest&&<line x1={x(nearest.iteration)} x2={x(nearest.iteration)} y1={top} y2={height-bottom} stroke="#7a8993" strokeDasharray="4 4"/>}</svg>
 <div className="chart-inspector" aria-live="polite">{nearest?<><strong>原生迭代编号 {nearest.iteration}</strong>{visible.map(s=>{const v=kind==='residuals'?nearest.residuals?.[s.key]:nearest.temperatures?.[s.key]?.value;return <span key={s.key}><i style={{background:s.color}}/>{s.key} <b>{v==null?'无采样':format(v)} {kind==='temperatures'?nearest.temperatures?.[s.key]?.unit:''}</b></span>})}<small>{nearest.observed_at?new Date(nearest.observed_at).toLocaleString():'采样时间未提供'} · {nearest.source}</small></>:<span>移动指针查看原生迭代编号对应的数值，也可使用下方滑块。</span>}</div>
 <label className="chart-slider">查看原生迭代编号<input aria-label="查看原生迭代数据" type="range" min="0" max={Math.max(0,metricPoints.length-1)} value={nearest?metricPoints.indexOf(nearest):0} onChange={e=>setHover(metricPoints[Number(e.target.value)]?.iteration??null)}/></label></div>}
 <div className="chart-legend">{all.map(s=><button key={s.key} aria-pressed={!hidden.includes(s.key)} onClick={()=>setHidden(old=>old.includes(s.key)?old.filter(k=>k!==s.key):[...old,s.key])}><i style={{background:s.color}}/>{s.key}</button>)}</div><footer className="chart-foot">{metricPoints.length.toLocaleString()} 个真实样本 · 原生迭代编号（含载入 Data 历史起点） · 大数据保留极值降采样 · 悬停读取原始值 · 缺测不补值</footer></section>;
}
