/** One provider call per request; the output tool carries JSON and never executes. */
import { createServer } from 'node:http';
import { writeFileSync } from 'node:fs';
import { BlockAssembler } from '../../vendor/deepseek-harness/packages/llm/llm/lib/index.js';

export const name = 'fluent-structured-model';
export const inject = ['llm'];

/** Own the authenticated loopback listener and abort requests on unload. */
export function apply(ctx, config) {
  ctx.effect(() => {
    const active = new Set();
    const server = createServer(async (req, res) => {
      if (req.method !== 'POST' || req.url !== '/infer' || req.headers.authorization !== `Bearer ${config.token}`) {
        res.writeHead(403); res.end(); return;
      }
      const controller = new AbortController();
      active.add(controller);
      const timer = setTimeout(() => controller.abort(), config.timeoutMs);
      res.on('close', () => { if (!res.writableEnded) controller.abort(); });
      try {
        let raw = '';
        for await (const chunk of req) {
          raw += chunk.toString('utf8');
          if (raw.length > 4_000_000) throw new Error('REQUEST_TOO_LARGE');
        }
        const input = JSON.parse(raw);
        if (typeof input.prompt !== 'string' || typeof input.system_prompt !== 'string'
          || !input.schema || input.schema.type !== 'object') throw new Error('INVALID_REQUEST');
        const call = await ctx.llm.prepareCall({ provider: config.provider, model: config.model,
          maxTokens: config.maxTokens, reasoningEffort: input.reasoningEffort }, controller.signal);
        const assembler = new BlockAssembler();
        let outputBytes = 0;
        const request = { ...call.config, messages: [{ role: 'user', content: [{ type: 'text', text: input.prompt }] }],
          system: `${input.system_prompt}\nReturn exactly one emit_json call matching its schema. This is a structured response, not permission to execute software.`,
          tools: [{ name: 'emit_json', description: 'Return the structured JSON proposal. No software action is performed.',
            parameters: input.schema }], signal: controller.signal };
        for await (const chunk of call.stream(request)) {
          outputBytes += Buffer.byteLength(JSON.stringify(chunk));
          if (outputBytes > 4_000_000) throw new Error('OUTPUT_TOO_LARGE');
          assembler.push(chunk);
        }
        controller.signal.throwIfAborted();
        const blocks = assembler.blocks();
        const outputs = blocks.filter(block => block.type === 'tool-call');
        if (assembler.finish?.kind === 'error') {
          const failure = new Error('MODEL_REQUEST_FAILED');
          failure.code = assembler.finish.failure.code;
          failure.finish = assembler.finish;
          throw failure;
        }
        if (assembler.finish?.kind !== 'tool-calls' || outputs.length !== 1 || outputs[0].name !== 'emit_json') {
          const failure = new Error('STRUCTURED_OUTPUT_REQUIRED');
          failure.finish = assembler.finish;
          failure.outputTypes = blocks.map(block => block.type);
          throw failure;
        }
        const value = JSON.parse(outputs[0].arguments);
        if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('JSON_OBJECT_REQUIRED');
        res.writeHead(200, { 'content-type': 'application/json' });
        res.end(JSON.stringify({ value, usage: assembler.usage, finish: assembler.finish.kind,
          provider: config.provider, model: config.model, providerCalls: 1 }));
      } catch (error) {
        const diagnostic = JSON.stringify({ code: error.code, message: String(error),
          finish: error.finish, outputTypes: error.outputTypes });
        writeFileSync(config.errorFile, diagnostic.split(process.env.DSH_FLUENT_API_KEY).join('[redacted]').split(config.token).join('[redacted]'));
        // Provider text can contain echoed credentials or prompts; only stable codes cross the wire.
        const code = controller.signal.aborted ? 'MODEL_CANCELLED_OR_TIMED_OUT'
          : error.code === 'TIMEOUT' ? 'MODEL_TIMEOUT'
          : ['STRUCTURED_OUTPUT_REQUIRED', 'JSON_OBJECT_REQUIRED', 'REQUEST_TOO_LARGE', 'OUTPUT_TOO_LARGE', 'INVALID_REQUEST'].includes(error.message)
            ? error.message : 'MODEL_REQUEST_FAILED';
        res.writeHead(502, { 'content-type': 'application/json' });
        res.end(JSON.stringify({ error: { code, message: code === 'MODEL_TIMEOUT'
          ? '模型请求超时，请检查本项目代理设置与服务商连接。'
          : 'DSH 模型请求失败；请检查配置、连接或结构化输出。' } }));
      } finally { clearTimeout(timer); active.delete(controller); }
    });
    server.listen(0, '127.0.0.1', () => {
      writeFileSync(config.readyFile, JSON.stringify({ port: server.address().port, pid: process.pid }));
    });
    return async () => {
      for (const controller of active) controller.abort();
      server.closeAllConnections();
      await new Promise(resolve => server.close(resolve));
    };
  });
}
