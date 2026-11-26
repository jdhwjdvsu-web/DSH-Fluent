const fields: [string, string, number][] = [
  ['housing_mass_kg', '壳体质量 kg', 2],
  ['mass_change_pct', '较 A 质量变化 %', 2],
  ['temperature_max_K', '最高温 K', 4],
  ['temperature_mean_K', '体积平均温 K', 4],
  ['temperature_base_K', '基底温 K', 4],
  ['temperature_surface_max_K', '表面最高温 K', 4],
  ['temperature_surface_mean_K', '表面平均温 K', 4],
  ['average_temperature_gradient_K_m', '平均温度梯度 K/m', 4],
  ['thermal_resistance_K_W', '热阻 K/W', 6],
  ['resistance_improvement_pct', '较 A 热阻改善 %', 3],
  ['interface_heat_W', '壳体流体界面热流 W', 4],
  ['heater_fluid_heat_W', '发热块直接向流体热流 W', 4],
  ['heater_housing_heat_W', '发热块与壳体接触热流 W', 4],
  ['fluid_port_heat_W', '流体边界净热流 W', 4],
  ['outlet_temperature_K', '出口质量加权温 K', 4],
  ['conductance_per_mass_W_K_kg', '单位质量热导 W/(K·kg)', 6],
];

type Row = {
  group: string;
  material: string;
  gate_status: string;
  gate_passed?: boolean;
  job_id?: string;
  artifacts?: Record<string, {sha256: string; bytes: number}>;
  gradient_reason?: string;
  gradient_method?: string;
  [key: string]: unknown;
};

type Comparison = {
  rows: Row[];
  baseline_comparison: string;
  research_status: string;
  independent_verification?: {verified?: boolean; allowed_difference?: number; absolute_difference?: number};
  thermal_resistance_definition: string;
  comparison_6063: {status: string; reason?: string; delta_T_base_K?: number; window_screen_K?: number; window_mean_delta_K?: number};
};

function formatted(value: unknown, digits: number) {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—';
}

function ComparedValues({rows, field, title, unit}: {rows: Row[]; field: string; title: string; unit: string}) {
  const values = rows.flatMap(row => {
    const value = row[field];
    return (field === 'housing_mass_kg' || row.gate_passed) && typeof value === 'number' && value >= 0
      ? [{group: row.group, value}] : [];
  });
  if (!values.length) return null;
  const maximum = Math.max(...values.map(item => item.value), Number.EPSILON);
  return <figure><figcaption>{title}</figcaption>{values.map(item =>
    <p key={item.group}><strong>{item.group}</strong>{' '}
      <meter min={0} max={maximum} value={item.value} aria-label={title + ' ' + item.group}/>{' '}
      {formatted(item.value, field === 'housing_mass_kg' ? 2 : 6)} {unit}
    </p>)}</figure>;
}

export function MaterialComparison({value, task}: {value: Comparison; task: string}) {
  const distinguishability = value.comparison_6063;
  return <section aria-label="五材料散热对照">
    <h2>五材料散热对照</h2>
    <p><a href={'/api/ui/tasks/' + encodeURIComponent(task) + '/material-report.md'}>下载科研报告</a></p>
    <p>科研证据 {value.research_status === 'QUALIFIED' ? '合格' : '待补齐'} · 独立复算 {value.independent_verification?.verified ? '通过' : '尚无合格记录'}</p>
    <p>{value.thermal_resistance_definition} · {value.baseline_comparison === 'QUALIFIED_CURRENT_A' ? '对照为本批 A 组' : '本批 A 组尚无合格结果'}</p>
    <div className="tablewrap"><table className="tbl">
      <thead><tr><th>组别</th><th>壳体材料</th><th>Gate</th>{fields.map(([key, label]) => <th key={key}>{label}</th>)}</tr></thead>
      <tbody>{value.rows.map(row => <tr key={row.group}>
        <th scope="row">{row.group}</th><td>{row.material}</td><td>{row.gate_status}</td>
        {fields.map(([key, , digits]) => <td key={key}>
          {key === 'housing_mass_kg' || key === 'mass_change_pct' || row.gate_passed ? formatted(row[key], digits) : '—'}
        </td>)}
      </tr>)}</tbody>
    </table></div>
    <p>6063-T5 可分辨性 {distinguishability.status === 'NOT_RESOLVED' ? '未分辨' : '证据不足'} · ΔTbase {formatted(distinguishability.delta_T_base_K, 6)} K · 201 点均值差 {formatted(distinguishability.window_mean_delta_K, 6)} K · 窗口判读带 {formatted(distinguishability.window_screen_K, 6)} K</p>
    <div className="material-charts">
      <ComparedValues rows={value.rows} field="thermal_resistance_K_W" title="等效热阻" unit="K/W"/>
      <ComparedValues rows={value.rows} field="housing_mass_kg" title="壳体质量估算" unit="kg"/>
    </div>
    {value.rows.filter(row => row.job_id).map(row =>
      <details key={row.group}><summary>{row.group} · {row.material} · {row.job_id}</summary>
        {row.gradient_reason && <p>温度梯度证据 {row.gradient_reason}</p>}
        {row.gradient_method && <p>温度梯度由已保存的 Fluent 温度场和四面体网格重建。</p>}
        {Object.entries(row.artifacts || {}).map(([key, receipt]) => {
          const url = '/api/ui/tasks/' + encodeURIComponent(task) + '/material-artifacts/' + encodeURIComponent(row.job_id!) + '/' + encodeURIComponent(key);
          const title = key === 'temperature_image' ? '壳体温度云图' : key === 'velocity_image' ? 'XY 截面速度场' : key === 'case' ? '求解 Case' : '求解 Data';
          return <figure key={key}>
            <figcaption><a href={url}>{title}</a></figcaption>
            {key.endsWith('_image') && <img src={url} alt={row.group + ' ' + title} loading="lazy" style={{width: '100%', maxWidth: 840}}/>}
            <small>SHA256 <code>{receipt.sha256}</code></small>
          </figure>;
        })}
      </details>)}
  </section>;
}
