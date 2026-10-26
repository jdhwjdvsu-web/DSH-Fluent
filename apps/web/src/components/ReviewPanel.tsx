import {type Projection,type Stage} from '../api';
export function ReviewPanel({state,stage}:{state:Projection;stage:Stage}){
 const draft=state.stages[stage]?.draft;
 return <><div className="right-head"><strong>研究方案与证据</strong></div><div className="right-body">{draft?<pre style={{whiteSpace:'pre-wrap'}}>{JSON.stringify(draft.payload.content,null,2)}</pre>:<p>DSH 会在分析和执行过程中记录方案与验证证据。</p>}</div></>;
}
