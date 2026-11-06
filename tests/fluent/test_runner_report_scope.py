"""Offline serialized Runner regression; no MCP/Fluent connection is opened."""
import asyncio
import hashlib

import pytest

from dsh_fluent.iteration_extension import IterationExtensionPolicy
from dsh_fluent.runner import FluentExperimentRunner,FluentStateUncertainError
from dsh_fluent.spec import ExperimentSpec
from .test_validity import optimization_spec


@pytest.mark.parametrize('capture',[False,True,'missing_ack','disconnected'])
@pytest.mark.parametrize('extend', [False, True])
def test_report_normalization_before_and_after_extension(tmp_path, monkeypatch, extend,capture):
    case = tmp_path / 'case.cas.h5'; case.write_bytes(b'offline case')
    data = tmp_path / 'data.dat.h5'; data.write_bytes(b'offline data')
    guard = dict(data_file=str(data), data_sha256=hashlib.sha256(data.read_bytes()).hexdigest(),
                 heat_source_W=100, heat_net_report='heat', mass_in_report='in', mass_out_report='out',
                 temperature_reports=['max', 'avg'], window=201, temperature_span_K=.1,
                 heat_relative_tolerance=.01, mass_relative_tolerance=.001, pseudo_courant=1)
    policy = dict(base_iterations=1000, extension_iterations=250, maximum_iterations=2500,
                  thermal_window_size=201, temperature_stability_thresholds={'max':.1, 'avg':.1},
                  residual_thresholds={'continuity':.001,'energy':1e-6},
                  mass_balance_threshold=.001, energy_balance_threshold=.01, policy_version=1,
                  preset_basis=[{'source_id':'offline regression'}], confidence=.25, assumptions=['test'])
    policy['digest'] = IterationExtensionPolicy.fingerprint(policy)
    raw = optimization_spec().to_dict()
    raw['connection'].update(connect_kwargs={'case_file_name':str(case)},
                             baseline_sha256=hashlib.sha256(case.read_bytes()).hexdigest())
    raw['solver'] = dict(initialization='none', iterations=1000, thermal_guard=guard,
                         residual_thresholds=policy['residual_thresholds'], iteration_extension_policy=policy)
    raw['execution_contract'] = {'execution_context_mode':'FRESH_CONTROLLED'}
    if capture:raw['execution_contract']['diagnostic_capture']={'reports':['max','avg'],'required_metrics':['max','avg']}
    runner = FluentExperimentRunner(ExperimentSpec.from_dict(raw), tmp_path / 'run')
    runner._client = object()
    calls = []
    save_calls=[]
    async def status(*args, **kwargs):
        if capture=='disconnected' and len(calls)==(2 if extend else 1):
            return dict(connected=False,mcp_server_epoch_id='offline',connection_generation=1)
        return dict(connected=True, mcp_server_epoch_id='offline', connection_generation=1,
                    context_generation=len(calls)+len(save_calls)+1)
    async def execute(client, code):
        if 'VEGAPUNK_DIAGNOSTIC_CAPTURE=' in code:
            save_calls.append(code)
            folder=tmp_path/'run/diagnostic-capture/offline'
            (folder/'final.cas.h5').write_bytes(b'SYNTHETIC_FINAL_CASE')
            (folder/'final.dat.h5').write_bytes(b'SYNTHETIC_FINAL_DATA')
            return dict(status='ok',stdout='' if capture=='missing_ack' else 'VEGAPUNK_DIAGNOSTIC_CAPTURE='+repr({'save_acknowledged':True}))
        start = 2500 if not calls else 3500
        budget = 1000 if not calls else 250
        calls.append(code)
        if capture:
            path=tmp_path/'run/diagnostic-capture/offline/iterations.out'
            if not path.exists():path.write_text('"Iteration" "max" "avg"\n2500 328 327\n')
            with path.open('a') as stream:stream.write(''.join(f'{i} 328 327\n' for i in range(start+1,start+budget+1)))
        history = [dict(heat=[.05,'W'], **{'in':[.05,'kg/s'], 'out':[-.05,'kg/s']},
                        max=[328.,'K'], avg=[327.,'K']) for _ in range(201)]
        if extend and len(calls)==1:
            history[0]['max'][0] += .25
        payload = dict(parameters={'velocity':.55}, computed_reports={'outlet-temperature':[300.,'K'],
                       'mass-in':[.05,'kg/s'], 'mass-out':[-.05,'kg/s']}, thermal_history_raw=history)
        payload['execution_context_load_ack'] = dict(state='VALID', case_load_acknowledged=True,
            case_sha256=raw['connection']['baseline_sha256'], data_load_acknowledged=True,
            data_sha256=guard['data_sha256'])
        stdout = 'iter continuity x-velocity y-velocity z-velocity energy k omega time/iter\n'
        stdout += '\n'.join(f'{i+start} .0001 .0001 .0001 .0001 1e-7 .0001 .0001 0:00:00 {max(budget-201-i,0)}' for i in range(budget+1))
        return dict(status='ok', stdout=stdout+'\nVEGAPUNK_FLUENT_RESULT='+repr(payload))
    monkeypatch.setattr(runner, '_call', status)
    monkeypatch.setattr(runner, '_validated_run_code', execute)
    if isinstance(capture,str):
        with pytest.raises(FluentStateUncertainError):asyncio.run(runner.evaluate_point({'velocity':.55},name='offline'))
        assert runner._state_uncertain
        assert len(save_calls)==(1 if capture=='missing_ack' else 0)
        assert len(calls)==(2 if extend else 1)
        # Uncertain state blocks cleanup takeover and duplicate execution.
        assert 'uncertain' in asyncio.run(runner.close_session())
        return
    result = asyncio.run(runner.evaluate_point({'velocity':.55}, name='offline'))
    assert len(calls) == (2 if extend else 1)
    assert result['iterations_actual'] == (1250 if extend else 1000)
    assert result['stop_reason'] == 'CONVERGED'
    assert result['thermal_guard']['passed'] is True
    if capture:
        manifest=result['diagnostic_capture']
        assert len(save_calls)==1 and manifest['status']=='COMPLETE'
        assert manifest['provenance']['actual_added']==(1250 if extend else 1000)
        assert manifest['provenance']['input_data_sha256']==guard['data_sha256']
        assert manifest['provenance']['save_phase']=='AFTER_CONFIRMED_SOLVE'
        assert manifest['provenance']['native_start']==2500
        assert manifest['history']['records'][0]['added_iteration']==1
        assert manifest['history']['records'][-1]['added_iteration']==(1250 if extend else 1000)
    assert result['temperature_history'][-1]['temperatures']['max']['value'] == 328.
    assert (tmp_path/'run/iteration_checks/offline.json').exists()

    if capture:
        assert result['diagnostic_capture']['status']=='COMPLETE'
        assert len(result['diagnostic_capture']['history']['records'])==result['iterations_actual']
        assert 'final.dat.h5' in result['diagnostic_capture']['files']
