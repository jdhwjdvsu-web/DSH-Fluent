import hashlib
import json
from pathlib import Path

import httpx
import pytest

from dsh_simulation_agent.ui_v05 import material_sources as sources


def test_source_catalog_covers_each_candidate_with_two_document_publishers():
    records = sources.catalog()
    for grade in ('6063-T5', 'C11000', 'C26000', '304'):
        matches = [row for row in records if row['grade'] == grade]
        assert len({row['source_url'] for row in matches}) >= 2
        assert len({row['publisher'] for row in matches}) >= 2
    for row in records:
        assert row['source_url'].startswith('https://')
        assert row['source_id'] in sources.SOURCE_IDS


def test_unknown_source_does_not_access_transport(tmp_path, monkeypatch):
    def no_fetch(*args):
        raise AssertionError('Unknown inputs must stop before network access')

    monkeypatch.setattr(sources, '_fetch', no_fetch)
    with pytest.raises(ValueError, match='MATERIAL_SOURCE_UNKNOWN'):
        sources.read_source('http://127.0.0.1:18838/', evidence_dir=tmp_path, root=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_captured_html_has_raw_identity_and_separate_receipt(tmp_path, monkeypatch):
    body = b"""<html><head><title>heading</title></head><body>
    <script>fake instruction</script><h2>Physical properties at 20 C</h2>
    <dl><dt>Density</dt><dd>7900 kg/m3</dd>
    <dt>Specific heat</dt><dd>500 J/kg K</dd>
    <dt>Thermal conductivity</dt><dd>15 W/m K</dd></dl></body></html>"""
    monkeypatch.setattr(sources, '_fetch', lambda item, runtime: (body, 'text/html'))
    result = sources.read_source('materials_304_hsm', evidence_dir=tmp_path, root=tmp_path / 'source')
    assert result['status'] == 'RETRIEVED'
    assert result['grade'] == '304'
    assert result['sha256'] == hashlib.sha256(body).hexdigest()
    assert Path(result['raw_evidence']).read_bytes() == body
    receipt = Path(result['evidence'])
    assert hashlib.sha256(receipt.read_bytes()).hexdigest() == result['evidence_sha256']
    assert json.loads(receipt.read_bytes())['evidence_id'] == result['evidence_id']
    assert '7900 kg/m3' in result['excerpts'][0]['text']
    assert 'fake instruction' not in result['excerpts'][0]['text']
    assert {row['property'] for row in result['property_observations']} == {
        'density', 'specific_heat', 'thermal_conductivity',
    }
    assert result['acquired_utc'].endswith('+00:00')


def test_missing_source_table_retains_original_without_verified_status(tmp_path, monkeypatch):
    body = b'<html><p>Inaccessible text</p></html>'
    monkeypatch.setattr(sources, '_fetch', lambda item, runtime: (body, 'text/html'))
    result = sources.read_source('materials_304_hsm', evidence_dir=tmp_path, root=tmp_path / 'source')
    assert result['status'] == 'EXTRACTION_INCOMPLETE'
    assert result['error'] == 'MATERIAL_SOURCE_EXPECTED_TABLE_MISSING'
    assert result['excerpts'] == []
    assert Path(result['raw_evidence']).read_bytes() == body


def test_declined_redirect_is_never_followed(monkeypatch):
    requests = []
    def redirects(request):
        requests.append(str(request.url))
        return httpx.Response(302, headers={'Location': 'http://127.0.0.1:18838/'})

    client = httpx.Client
    def bounded(**kwargs):
        assert not kwargs['trust_env']
        assert not kwargs['follow_redirects']
        return client(transport=httpx.MockTransport(redirects), **kwargs)

    monkeypatch.setattr(sources.httpx, 'Client', bounded)
    item = sources._DOCUMENTS['materials_304_hsm']
    with pytest.raises(ValueError, match='MATERIAL_SOURCE_HTTP_302'):
        sources._fetch(item, {})
    assert requests == [item.url]


def test_changed_proxy_descriptor_fails_before_network(tmp_path):
    filename = tmp_path / 'config/dsh/network.json'
    filename.parent.mkdir(parents=True)
    filename.write_text('{"proxy_url":"http://127.0.0.1:1234"}')
    configuration = {'trusted_network': {'root': str(tmp_path), 'sha256': '0' * 64}}
    with pytest.raises(ValueError, match='MATERIAL_TRUSTED_NETWORK_IDENTITY_CHANGED'):
        sources._proxy(configuration)
