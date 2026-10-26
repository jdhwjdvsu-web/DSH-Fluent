/** P1 native tool registration. No filesystem, process, solve or write tool. */
export const name = 'simulation-agent-tools';
export const inject = ['tools'];

export function apply(ctx, config) {
  const allowed = new Set(config.tools.map(tool => tool.name));
  // Monotonic guard: a future accidental producer cannot expand the P1 tool set.
  ctx.tools.guard(exec => {
    if (allowed.has(exec.name)) {
      return config.nativeStandard && exec.agent?.id !== config.sessionId ? 'ENGINEERING_SESSION_IDENTITY_REJECTED' : undefined;
    }
    return config.nativeStandard ? undefined : 'P1_READ_ONLY_TOOLSET';
  });
  for (const definition of config.tools) {
    ctx.tools.register({
      name: definition.name,
      description: definition.description,
      parameters: definition.parameters,
      output: {
        schema: { type: 'object', additionalProperties: true },
        render: (_args, value) => [{ type: 'text', text: JSON.stringify(value) }],
      },
      async execute(args, exec) {
        // The bearer is process-only; it is never placed in patches or Session events.
        const response = await fetch(config.endpoint, {
          method: 'POST',
          headers: { 'content-type': 'application/json', authorization: `Bearer ${process.env.SIMULATION_TOOL_TOKEN}` },
          body: JSON.stringify({ name: definition.name, arguments: args,
            session_id: exec.agent.id, call_id: exec.callId }),
          signal: AbortSignal.any([exec.signal, AbortSignal.timeout(config.timeoutMs)]),
        });
        if (!response.ok) throw new Error(`PLATFORM_TOOL_HTTP_${response.status}`);
        const result = await response.json();
        if (config.nativeStandard && result?.ok === false) {
          throw new Error(JSON.stringify({code: 'PLATFORM_TOOL_FAILURE', tool: definition.name,
            error: result.error, session_id: result.session_id, call_id: result.call_id}));
        }
        return result;
      },
    });
  }
}
