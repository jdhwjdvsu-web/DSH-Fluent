/** Reuse native registration and monotonic tool guard; official model waterfall budget. */
import { apply as register } from '../simulation-agent/plugin.mjs';
export const name = 'simulation-agent-p3-tools';
export const inject = ['tools', 'llm'];
export function apply(ctx, config) {
  register(ctx, config);
  ctx.on('llm/stream', async function* (_options, next) {
    const response = await fetch(new URL('/internal/p3/model-budget', config.endpoint), {
      method: 'POST', headers: { authorization: `Bearer ${process.env.SIMULATION_TOOL_TOKEN}` },
      signal: AbortSignal.timeout(5000),
    });
    if (!response.ok) throw new Error('P3_MODEL_REQUEST_NOT_AUTHORIZED');
    const receipt = await response.json();
    if (!receipt.ok) throw new Error('P3_MODEL_REQUEST_BUDGET_EXHAUSTED');
    yield* next();
  });
}
