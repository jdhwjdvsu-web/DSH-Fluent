"""Module tests for diagnostic fidelity; no Fluent requests."""
from dsh_simulation_agent.capability_unlock.native import native_output_excerpt

def test_native_precondition_is_preserved_without_large_structured_arrays():
    r=native_output_excerpt({'stdout':'Error at Node 0: Export_data: data must be initialized.\n'
        'UNLOCK_RESULT={"huge":"'+('x'*100000)+'"}', 'stderr':''})
    assert 'Export_data: data must be initialized.' in r['text']
    assert 'UNLOCK_RESULT' not in r['text'] and 'huge' not in r['text']
    assert not r['truncated'] and r['structured_result_excluded']

def test_diagnostic_excerpt_redacts_credentials_and_bounds_output():
    text='Authorization: Bearer offline-secret\nAPI_KEY=offline-key\nCookie: offline-cookie\n'
    text+='START\n'+('x'*20000)+'\nEND data must be initialized.'
    r=native_output_excerpt({'stdout':text,'stderr':''})
    assert r['truncated'] and len(r['text'])<8300
    assert 'offline-secret' not in r['text'] and 'offline-key' not in r['text'] and 'offline-cookie' not in r['text']
    assert 'END data must be initialized.' in r['text'] and 'START' in r['text']
