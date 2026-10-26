"""Legacy scientific configuration remains usable without human receipts or Fluent."""
from types import SimpleNamespace
import hashlib
import json

import pytest

from dsh_fluent.web_prior import conditions_view
from dsh_fluent.web_semantic import ConfigureSemanticRequest
from dsh_fluent.pre_simulation.effusion_configuration import ConventionConfigurationRequest
from dsh_fluent.pre_simulation.forced_convection_prior import ForcedConvectionEvidenceFirewall
from dsh_fluent.pre_simulation.semantic import ParameterDescriptor, user_fact
from dsh_fluent.pre_simulation.schema import NumericRange
from dsh_fluent.pre_simulation.variables import FeasibleRangeResolver
from .test_planning import profile


def test_validated_conditions_ignore_old_human_confirmation(tmp_path):
    (tmp_path / 'conditions_confirmation.json').write_text(json.dumps({'fingerprint': 'stale', 'confirmed_by': 'old-user'}))
    plan = {'variables': [], 'parameters': [], 'objective': {}, 'budget': {}}
    current = profile()
    identity = dict(task_id='task', conversation_revision=1, model_id=current['model_id'],
        case_sha256=current['case_sha256'], model_signature_sha256=current['signature_sha256'])
    graph = {**identity, 'resolved_task': {'executable': True, 'task': plan}}
    state = conditions_view(current, graph, task_id='task', conversation_revision=1, output_dir=tmp_path)
    assert state['status'] == 'ready' and state['ready']
    assert 'confirmation' not in state and 'can_confirm' not in state
    graph['validation_errors'] = ['invalid numeric configuration']
    assert conditions_view(current, graph, task_id='task', conversation_revision=1, output_dir=tmp_path)['status'] == 'blocked'


def test_scientific_request_schemas_do_not_take_human_authorization():
    assert 'explicit_confirmation' not in ConfigureSemanticRequest.model_fields
    assert 'authorize_no_solve_smoke' not in ConventionConfigurationRequest.model_fields


def test_verified_range_provenance_does_not_require_user_confirmation():
    bounds = NumericRange(lower=1, upper=3, unit='m/s')
    provenance = user_fact(bounds.model_dump(mode='json'), 'v1')
    provenance.readback_status = 'READBACK'
    descriptor = ParameterDescriptor(variable_id='velocity', label='velocity', category='velocity',
        unit='m/s', semantic_meaning='inlet velocity', semantic_provenance=provenance,
        native_source=provenance, allowed_range=bounds, allowed_range_provenance=provenance)
    intent = SimpleNamespace(hard_bounds={'velocity': bounds}, intent_id='intent')
    result = FeasibleRangeResolver().resolve_semantic(intent, descriptor, SimpleNamespace(profile_version='v1'))
    assert result.feasible_range == bounds
    descriptor.allowed_range_provenance.confidence_or_verification_status = 'UNVERIFIED'
    with pytest.raises(ValueError, match='verified provenance'):
        FeasibleRangeResolver().resolve_semantic(intent, descriptor, SimpleNamespace(profile_version='v1'))


def test_real_definition_evidence_seals_without_removed_approval_variable(monkeypatch):
    firewall = ForcedConvectionEvidenceFirewall()
    monkeypatch.setattr(firewall, 'validate', lambda request: True)
    request = SimpleNamespace(model_profile=SimpleNamespace(verification='VERIFIED', case_fingerprint='a'*64,
        readbacks={'velocity': SimpleNamespace(source='native-definition')}), model_dump=lambda **kw: {'definition': 'verified'})
    controls = dict(case_sha256='a'*64, data_sha256=None, metadata_sha256='b'*64,
        pressure_limit_pa=100, pressure_reference=dict(kind='static_gauge', unit='Pa', operating_pressure_pa=101325,
            source='native-definition', verification='VERIFIED'), paired_seeds=[11,23,42,67,101],
        scope='REAL_ADMITTED_DEFINITION', c_policy=dict(model_id='offline-test', prompt_sha256='c'*64,
            decoding_policy='deterministic', max_points=1, allowed_modes=['NONE','WARM_START']))
    bundle = firewall.seal(request, controls)
    assert len(bundle['evidence_firewall_digest']) == hashlib.sha256().digest_size * 2
    request.model_profile.readbacks['velocity'].source = 'offline-fixture'
    with pytest.raises(ValueError, match='Offline fixtures'):
        firewall.seal(request, controls)
