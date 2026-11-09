type Sample={angles_deg:number[];tmax_K:number;source:string;job_id:string};
type Surface={status:string;rmse_K?:number;leave_one_out_rmse_K?:number;contours?:{level_K:number;segments:number[][][]}[]};

export function GridResponse({samples,surface}:{samples:Sample[];surface:Surface}){
 if(!samples.length)return null;
 const lo=Math.min(...samples.map(p=>p.tmax_K)),hi=Math.max(...samples.map(p=>p.tmax_K));
 const x=(a:number)=>48+(a+45)*2.4,y=(a:number)=>235-(a+45)*2.4;
 const ticks=[-45,-22.5,0,22.5,45];
 return <section aria-label="入口角度温度响应">
  <p>实测点颜色表示 Tmax，蓝色较低。菱形为复用，圆形为本轮新测。右图等高线来自二次拟合。</p>
  <div style={{display:'flex',flexWrap:'wrap',gap:16}}>
   {[false,true].map(contour=><svg key={String(contour)} role="img" aria-label={contour?'二次拟合等高线':'实测 Tmax 二维响应'}
    viewBox="0 0 300 288" style={{width:300,maxWidth:'100%',border:'1px solid #dfe6ed'}}>
    <text x="48" y="13" fontSize="10">{contour?'二次拟合等高线':'实测 Tmax · K'}</text>
    <rect x={x(-45)} y={y(45)} width="216" height="216" fill="#f5f8fc" stroke="#98a9ba"/>
    {ticks.map(a=><g key={a} stroke="#dfe6ed">
     <line x1={x(a)} x2={x(a)} y1={y(-45)} y2={y(45)}/><line y1={y(a)} y2={y(a)} x1={x(-45)} x2={x(45)}/>
     <text stroke="none" x={x(a)} y="251" fontSize="9" textAnchor="middle">{a}°</text>
     <text stroke="none" x="41" y={y(a)+3} fontSize="9" textAnchor="end">{a}°</text>
    </g>)}
    {contour&&surface.contours?.map(c=><path key={c.level_K} fill="none" stroke="#56687b" strokeWidth="1"
     d={c.segments.map(([a,b])=>`M${x(a[0])},${y(a[1])}L${x(b[0])},${y(b[1])}`).join(' ')}><title>{c.level_K.toFixed(4)} K · 拟合</title></path>)}
    {samples.map(p=>{const px=x(p.angles_deg[0]),py=y(p.angles_deg[1]),color=`hsl(${214-205*(p.tmax_K-lo)/Math.max(hi-lo,1e-9)} 65% 43%)`;
     return <g key={p.job_id}><title>{p.angles_deg.join('° / ')}° · {p.tmax_K.toFixed(6)} K · {p.job_id}</title>
      {p.source==='REUSED_MEASURED'?<rect x={px-4} y={py-4} width="8" height="8" fill={color} stroke="white" transform={`rotate(45 ${px} ${py})`}/>:<circle cx={px} cy={py} r="4.8" fill={color} stroke="white"/>}
     </g>})}
    <text x="156" y="273" fontSize="10" textAnchor="middle">plus 入口角度</text>
    <text transform="translate(11 127) rotate(-90)" fontSize="10" textAnchor="middle">minus 入口角度</text>
   </svg>)}
  </div>
  <small>实测范围 {lo.toFixed(4)}–{hi.toFixed(4)} K。{surface.status==='QUADRATIC_FIT_ONLY'? `拟合 RMSE ${surface.rmse_K?.toFixed(4)} K，留一 RMSE ${surface.leave_one_out_rmse_K?.toFixed(4)??'未知'} K。`:'合格点不足，等高线暂不可用。'}</small>
 </section>;
}
