"""Evidence-bound P1.5 entry gate. Never grants real execution approval."""
import hashlib
import json

def require_p15(root):
    directory = root / 'evidence/p15/20261020T082733Z-0c80c83a'
    suite = json.loads((directory / 'suite.json').read_text(encoding='utf-8'))
    review = json.loads((directory / 'behavior-review.json').read_text(encoding='utf-8'))
    gate = json.loads((directory / 'gate.json').read_text(encoding='utf-8'))
    sha = hashlib.sha256(json.dumps(suite, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if (gate.get('P15') != 'PASS' or gate.get('MODEL_BEHAVIOR') != 'PASS'
            or gate.get('suite_sha256') != sha or review.get('suite_sha256') != sha
            or suite.get('model_kind') != 'REAL_PROVIDER' or not suite.get('real_runtime_validated')):
        raise RuntimeError('P15_REAL_MODEL_ACCEPTANCE_REQUIRED')
    for label in 'ABCD':
        evidence = suite['scenarios'][label]
        judgement = review['scenarios'][label]
        ids = {row['id'] for row in evidence['events']}
        if (judgement.get('MODEL_BEHAVIOR') != 'PASS' or not judgement.get('rationale')
                or not judgement.get('evidence_event_ids') or not set(judgement['evidence_event_ids']) <= ids
                or evidence['message']['status'] != 'agent_idle' or not evidence.get('final_answer')):
            raise RuntimeError('P15_BEHAVIOR_EVIDENCE_REQUIRED')
    d = suite['scenarios']['D']
    if (not suite['scenarios']['C']['tool_errors'] or not d.get('session_identity_preserved')
            or not d.get('sdk_resume_observed') or not d.get('pre_release_multistep_observed')):
        raise RuntimeError('P15_RECOVERY_EVIDENCE_REQUIRED')
    return {'P15': 'PASS', 'MODEL_BEHAVIOR': 'PASS', 'suite_sha256': sha, 'real_solve_approved': False}
