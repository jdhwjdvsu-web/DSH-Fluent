"""Trusted evidence roots retain traversal, existence and reparse protection."""
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from dsh_simulation_agent.capability_unlock.execution import ExecutionBroker
from dsh_simulation_agent.capability_unlock.model_execution import current_snapshot
from test_universal_execution import thermal


@pytest.fixture
def broker(tmp_path):
    c=SimpleNamespace(root=tmp_path/'source',workspace=tmp_path/'work',evidence=tmp_path/'evidence')
    for p in (c.root,c.workspace,c.evidence):p.mkdir()
    (c.root/'config/fluent/scientific-presets').mkdir(parents=True)
    return ExecutionBroker(c)


@pytest.mark.parametrize('root',['workspace','evidence','preset'])
def test_only_existing_artifacts_under_explicit_trusted_roots_are_accepted(broker,root):
    c=broker.controller
    parent={'workspace':c.workspace,'evidence':c.evidence,'preset':c.root/'config/fluent/scientific-presets'}[root]
    path=parent/'receipt.json';path.write_text('{}')
    assert broker._evidence_path(path)==path.resolve()


@pytest.mark.parametrize('kind',['relative','outside','sibling','traversal','missing','directory'])
def test_invalid_evidence_paths_are_rejected(broker,tmp_path,kind):
    c=broker.controller
    outside=tmp_path/'outside.json';outside.write_text('{}')
    sibling=tmp_path/'evidence-other';sibling.mkdir();(sibling/'receipt.json').write_text('{}')
    path={'relative':Path('receipt.json'),'outside':outside,'sibling':sibling/'receipt.json',
          'traversal':c.evidence/'..'/'outside.json','missing':c.evidence/'missing.json','directory':c.evidence}[kind]
    with pytest.raises(ValueError):broker._evidence_path(path)


def test_evidence_junction_cannot_escape_trusted_root(broker,tmp_path):
    escape=tmp_path/'outside-directory';escape.mkdir();(escape/'receipt.json').write_text('{}')
    link=broker.controller.evidence/'junction'
    if os.name=='nt':
        result=subprocess.run(['cmd','/c','mklink','/J',str(link),str(escape)],capture_output=True)
        assert result.returncode==0,result.stderr
    else:link.symlink_to(escape,target_is_directory=True)
    try:
        with pytest.raises(ValueError,match='REPARSE_POINT_REJECTED'):
            broker._evidence_path(link/'receipt.json')
    finally:
        assert link.resolve()==escape.resolve()
        if os.name=='nt':link.rmdir()
        else:link.unlink()


@pytest.mark.parametrize('task,session',[('foreign-task','session'),('task','foreign-session')])
def test_evidence_root_does_not_weaken_task_session_binding(thermal,task,session):
    broker,snapshot,_,_,_=thermal
    with pytest.raises(ValueError,match='NATIVE_SNAPSHOT_STALE_RESCAN'):
        current_snapshot(broker.controller,task,session,snapshot['snapshot_id'])


def test_external_raw_receipt_tamper_still_requires_rescan(thermal):
    broker,snapshot,plan,_,_=thermal
    import json
    record=json.loads(Path(snapshot['snapshot_path']).read_text())
    Path(record['raw_path']).write_text('CHANGED RECEIPT')
    with pytest.raises(ValueError,match='NATIVE_SNAPSHOT_STALE_RESCAN'):
        broker.compile('task','session',snapshot['snapshot_id'],plan)


def test_five_independent_angle_points_and_existing_budget_are_unchanged(thermal):
    broker,snapshot,plan,_,_=thermal
    for v in plan['proposal']['variables']:v.update(minimum=-45,maximum=45)
    plan.update(seconds=600,points=[{'theta_plus':x,'theta_minus':y} for x,y in
        [(0,0),(-45,-45),(-45,45),(45,-45),(45,45)]])
    plan['proposal']['termination'].update(max_trials=5,max_wall_time_seconds=600,maximum_failed_trials=2)
    from offline_scientific_reviews import fixture_reviews
    fixture_reviews(broker.controller,'task','session',plan)
    prepared=broker.compile('task','session',snapshot['snapshot_id'],plan)
    assert prepared['trial_limit']==5 and prepared['verification_limit']==1
    assert prepared['evaluations']==6 and prepared['seconds']==600
    assert [row['parameters'] for row in prepared['fixed_points']]==plan['points']
