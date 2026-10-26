import type {Model} from '../api';
export function ResearchSessionReview({grant,model,busy,approve,close}:{grant:any;model?:Model;busy:boolean;approve:()=>void;close:()=>void}){
  const p=grant.payload, persistent=!!p.trust, limits=p.contract.operation_limits;
  return <div className="grant-overlay"><section className="card grant-dialog" role="dialog" aria-modal="true" aria-labelledby="grant-title">
    <div className="cardhead"><strong id="grant-title">确认{persistent?'持久研发资源授权':'研发会话'} · R + D</strong><button className="btn sm" disabled={busy} onClick={close}>暂不授权</button></div>
    <div className="cardbody"><p>{model?.name} · 专用 Fluent 2026 R1 · 2 核</p>
      <p>普通工具查询、源代码候选修复和隔离测试长期可用，不依赖此授权。此处只批准所列真实资源操作。</p>
      <ul className="grant-scope">
        <li>{persistent?`同一用户、工作区、资源及代码身份下跨 Task/Session 复用；到期 ${new Date(p.trust.expires_at*1000).toLocaleString()}`:'本次会话有效'}。</li>
        <li>共享最多 {p.budget.operations} 次操作、累计预约连接时间 {p.budget.seconds} 秒；每次连接最多 {p.contract.connection_seconds||p.budget.seconds} 秒，求解迭代为 0。不自动续额。</li>
        <li>每次先备份真实 35 孔定义；最多 {limits.hole_axis_apply} 次单孔平移，每次两个端点同量平移 ≤ 0.1 mm，保持孔径 0.002 m、Cd 0.4、Point-Point、壁面关系及其他工况。此范围不允许导入旧 input.txt。</li>
        <li>创建或核验 wall_liner_avg_temp；最多 {limits.objective_create} 次报告操作、{limits.save_reload} 次保存及重载新副本。</li>
        <li>原模型不覆盖。资源、代码资格或范围变化需要重新授权。不确定写入失败停止继续操作；可随时撤销。</li>
        <li>E 初始化、求解及优化仍须合格具体计划和正式批准。</li>
      </ul>
      <p>授权 ID：<code>{grant.id}</code></p><p>Case SHA256：<code>{p.contract.expected_case_sha256}</code></p>
      <p>审批指纹：<code>{grant.fingerprint}</code></p><details><summary>完整范围、目录、代码身份与工具集合</summary><pre>{JSON.stringify(p,null,2)}</pre></details>
      <button className="btn gold block below" disabled={busy} onClick={approve}>确认上述持久 R/D 范围</button>
      <p>也可关闭弹窗后在聊天中输入“批准当前持久研发授权”。两种入口使用同一审批服务。</p>
    </div></section></div>
}
