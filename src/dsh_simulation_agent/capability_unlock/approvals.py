"""Human-only approval ingress. Both UI entrances delegate to existing ledgers.

No tool, model output, quote, or resumed transcript invokes this service.
"""
import asyncio
import re
from concurrent.futures import ThreadPoolExecutor
import threading
from contextlib import nullcontext
from .authorization import canonical, digest


def _in_running_loop():
    try:asyncio.get_running_loop()
    except RuntimeError:return False
    return True


def intent(text):
    text = text.strip().rstrip('。.!！').strip()
    phrases = {
        'code': ('批准应用当前修改',),
        'prior': ('接受当前先验', '接受先验审阅', '通过先验审阅'),
        'mapping': ('通过映射审阅', '接受映射审阅', '接受当前映射'),
        'D': ('批准当前 D 方案', '批准当前 D 级孔位修改方案', '批准当前 D 级修改方案'),
        'RD': ('批准当前持久研发授权', '批准当前 R/D 授权'),
        'E': ('批准当前执行计划',),
    }
    compact = re.sub(r'\s+', '', text)
    for category, values in phrases.items():
        if compact in {re.sub(r'\s+', '', v) for v in values}:
            return {'category': category, 'decision': 'accept'}
    match = re.fullmatch(r'(批准|拒绝)\s*(grant-[a-f0-9]{32})', text)
    if match:
        return {'category': 'grant', 'target': match[2], 'decision': 'accept' if match[1] == '批准' else 'revise'}
    if text in {'拒绝当前方案，请重新修改', '拒绝当前方案', '可以了', '继续吧', '同意', '批准'}:
        return {'category': 'any' if text.startswith('拒绝') else 'ambiguous', 'decision': 'revise'}
    return None


class ApprovalService:
    def __init__(self, controller):
        self.c = controller
        self.lock = threading.RLock()

    def identity(self, task, actor):
        app = self.c.app
        app.state.security.owns(actor, task)
        value = app.state.store.task(task)
        if value['stopped']:
            raise ValueError('TASK_STOPPED')
        if value['route'] != app.state.route:
            raise ValueError('TASK_ROUTE_CHANGED_NEW_TASK_REQUIRED')
        self.c.resources(task)
        return value

    def targets(self, task):
        state = self.c.app.state.reviews.current(task)
        targets = []
        for stage in ('prior', 'mapping'):
            item = state['stages'][stage]
            if item['status'] == 'AWAITING_REVIEW':
                draft = item['draft']
                targets.append({'category': stage, 'id': f"{task}:{stage}:v{draft['version']}",
                    'version': draft['version'], 'sha': draft['sha'],
                    'fingerprint': digest([task, stage, draft['version'], draft['sha'], draft['payload']])})
        for g in self.c.status(task)['grants']:
            if g['status'] == 'AWAITING_APPROVAL':
                targets.append({'category': g['payload']['level'], 'id': g['id'],
                    'version': g['payload'].get('trust', {}).get('version', 1),
                    'sha': g['fingerprint'], 'fingerprint': g['fingerprint']})
        changes = getattr(self.c.app.state, 'source_changes', None)
        candidate = changes.get(task) if changes else None
        if candidate and candidate['status'] == 'AWAITING_APPROVAL':
            targets.append({'category':'code','id':candidate['id'],'version':1,
                'sha':candidate['fingerprint'],'fingerprint':candidate['fingerprint']})
        return targets

    def apply(self, task, actor, *, category, target, fingerprint, decision='accept',
              source='button', message_id=None, draft_sha=None, feedback=''):
        # The native lease probe uses the existing synchronous MCP gateway.
        # ASGI callers must enter the whole transaction off-loop, BEFORE locks.
        # All ledger checks, deadline checks and compensation remain unchanged.
        if category=='E' and _in_running_loop():
            with ThreadPoolExecutor(max_workers=1,thread_name_prefix='trusted-e-approval') as worker:
                return worker.submit(self.apply,task,actor,category=category,target=target,
                    fingerprint=fingerprint,decision=decision,source=source,message_id=message_id,
                    draft_sha=draft_sha,feedback=feedback).result()
        if source not in {'button', 'chat'} or decision not in {'accept', 'revise'}:
            raise ValueError('INVALID_HUMAN_APPROVAL')
        with self.lock, self.c.grants.lock:
            current = self.identity(task, actor)
            store = self.c.app.state.store
            if source == 'chat':
                message = store.get_message(message_id)
                parsed = intent(message['text'])
                if message['task_id'] != task or not parsed:
                    raise ValueError('AUTHENTICATED_APPROVAL_MESSAGE_REQUIRED')
            if category == 'code':
                changes = getattr(self.c.app.state, 'source_changes', None)
                if not changes: raise ValueError('SOURCE_CHANGE_SERVICE_UNAVAILABLE')
                result = changes.approve(task, actor, target, fingerprint, decision)
                scope = {'changed_paths': sorted(result['changes']), 'source_sha256':result['source_sha256'],
                    'tests':result['tests']['counts'],'operations':['build_independent_development_instance'],
                    'fluent_authorized':False,'old_service_replacement':False}
                version, full_id, expected = 1, target, fingerprint
            elif category in {'prior', 'mapping'}:
                item = self.c.app.state.reviews.current(task)['stages'][category]
                draft = item['draft']
                if not draft or item['status'] == 'STALE':
                    raise ValueError('DRAFT_CHANGED_REVIEW_AGAIN')
                expected = digest([task, category, draft['version'], draft['sha'], draft['payload']])
                full_id = f"{task}:{category}:v{draft['version']}"
                if target != full_id or fingerprint != expected or draft_sha != draft['sha']:
                    raise ValueError('APPROVAL_IDENTITY_MISMATCH')
                rid = 'approval-' + digest([actor, task, full_id, expected, decision, feedback])
                result = self.c.app.state.reviews.review(task, rid, category, draft_sha, decision, feedback)
                scope = draft['payload']
                version = draft['version']
            else:
                g = self.c.grants.get(target)
                if category != g['payload']['level'] or fingerprint != g['fingerprint']:
                    raise ValueError('APPROVAL_IDENTITY_MISMATCH')
                if not self.c.grants.applicable(g, task, current['session_id']):
                    raise ValueError('GRANT_TASK_SESSION_MISMATCH')
                self.c.grants._identity(g)
                handoff=(self.c.execution.approval_lease(task,current['session_id'],g)
                         if category=='E' and decision=='accept' and not g['approved'] else nullcontext())
                with handoff:
                    if g['approved'] and decision == 'accept':
                        self.c.grants.check(target, task, current['session_id'], g['payload']['operations'][0])
                        allowed={'APPROVED','EXHAUSTED'} if category=='E' else {'APPROVED'}
                        if g['actor'] != actor or g['status'] not in allowed:
                            raise ValueError('CURRENT_APPROVAL_REQUIRED')
                        if category=='E' and g['payload']['contract']['reviews']!=self.c.app.state.reviews.current(task)['review_chain_sha256']:
                            raise ValueError('E_LEASE_REVIEW_CHAIN_CHANGED')
                        result = g
                    elif decision == 'revise':
                        self.c.grants.revoke(target, task, current['session_id'])
                        result = self.c.grants.get(target)
                    else:
                        result = self.c.grants.approve(target, fingerprint, task=task,
                            session=current['session_id'], actor=actor)
                scope = g['payload']
                version = scope.get('trust', {}).get('version', 1)
                full_id = target
                expected = fingerprint
            receipt = {'task_id': task, 'session_id': current['session_id'], 'actor': actor,
                'source': source, 'message_id': message_id, 'category': category, 'target_id': full_id,
                'version': version, 'sha256': draft_sha or expected, 'fingerprint': expected,
                'decision': decision, 'resource_scope': scope, 'solver_started': False}
            receipt_id = 'human-approval:' + digest([actor, task, full_id, expected, decision, feedback])
            store.event(task, 'ui.approval', receipt, receipt_id)
            return {'approval': receipt, 'result': result}

    def review_button(self, task, actor, body):
        item = self.c.app.state.reviews.current(task)['stages'][body.stage]
        draft = item['draft']
        if not draft:
            raise ValueError('DRAFT_CHANGED_REVIEW_AGAIN')
        return self.apply(task, actor, category=body.stage,
            target=f"{task}:{body.stage}:v{draft['version']}",
            fingerprint=digest([task, body.stage, draft['version'], draft['sha'], draft['payload']]),
            draft_sha=body.draft_sha, decision=body.decision, feedback=body.feedback)

    def chat(self, task, message, actor):
        parsed = intent(message.text)
        if parsed is None:
            return None
        # Offload before taking this RLock: apply() re-enters it on the same
        # worker thread. Moving only apply() would deadlock the chat entrance.
        if _in_running_loop():
            with ThreadPoolExecutor(max_workers=1,thread_name_prefix='trusted-approval-chat') as worker:
                return worker.submit(self.chat,task,message,actor).result()
        with self.lock:
            self.identity(task, actor)
            store = self.c.app.state.store
            try:
                old = store.get_message(message.message_id)
            except KeyError:
                old = None
            if old:
                if old['task_id'] != task or old['text'] != message.text:
                    raise ValueError('IDEMPOTENCY_CONFLICT')
                return {'message': old, 'duplicate': True}
            store.message(task, message.message_id, message.text)
            targets = [t for t in self.targets(task) if
                (parsed['category'] == 'any' or parsed['category'] == t['category'] or
                 (parsed['category'] == 'grant' and t['id'] == parsed['target']))]
            if len(targets) != 1:
                result = {'code': 'APPROVAL_TARGET_REQUIRED', 'approval_applied': False,
                          'message': '请指定待审批目标；含糊指令不会授权。', 'pending': self.targets(task)}
                store.event(task, 'ui.approval_clarification', result)
            else:
                t = targets[0]
                try:
                    result = self.apply(task, actor, category=t['category'], target=t['id'],
                        fingerprint=t['fingerprint'], draft_sha=t['sha'] if t['category'] in {'prior','mapping'} else None,
                        decision=parsed['decision'], source='chat', message_id=message.message_id,
                        feedback=message.text if parsed['decision'] == 'revise' else '')
                except ValueError as exc:
                    result = {'code': str(exc), 'approval_applied': False}
                    store.event(task, 'ui.approval_failed', result)
            store.set_message(message.message_id, 'approval_processed', result=result)
            return {'message': store.get_message(message.message_id), 'duplicate': False,
                    'approval_result': result}
