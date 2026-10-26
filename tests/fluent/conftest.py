"""Legacy API tests do not depend on a retired static UI distribution."""
import pytest


@pytest.fixture(autouse=True)
def offline_static_shell(tmp_path, monkeypatch):
    from dsh_fluent import web
    if not web.DEFAULT_UI_DIR.is_dir():
        folder = tmp_path / 'offline-static-shell'
        folder.mkdir()
        (folder / 'index.html').write_text('Offline API test shell', encoding='utf-8')
        original=web.ApplicationPaths.__post_init__
        def init(paths):
            original(paths)
            object.__setattr__(paths,'ui_root',folder)
        monkeypatch.setattr(web.ApplicationPaths,'__post_init__',init)
