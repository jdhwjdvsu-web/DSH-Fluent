"""Distribution checks only; no Fluent connection, code execution or model request."""
import importlib
from importlib.resources import files
import pytest

@pytest.mark.parametrize('name', [
    'dsh_simulation_agent.p2_api', 'dsh_simulation_agent.p2_tools',
    'dsh_simulation_agent.p3.sandbox', 'dsh_simulation_agent.p3.tools',
    'dsh_simulation_agent.p3.validation', 'dsh_simulation_agent.p4.controlled',
    'dsh_simulation_agent.p4.execution', 'dsh_simulation_agent.p4.native',
    'dsh_simulation_agent.p4.tools', 'dsh_simulation_agent.p4.verification',
    'dsh_simulation_agent.p5.research', 'dsh_fluent_worker.fluent_worker',
])
def test_distributed_module_import_does_not_require_fluent(name):
    assert importlib.import_module(name) is not None

def test_installed_package_contains_required_non_python_resources():
    assert files('dsh_fluent').joinpath('assets/config/mixing_elbow.example.json').is_file()
    assert files('dsh_fluent').joinpath('assets/LICENSE').is_file()
    assert files('dsh_simulation_agent').joinpath('monitor.html').is_file()
    assert files('dsh_simulation_agent').joinpath('p2_assets/workbench.js').is_file()

