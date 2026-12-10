import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ORCA_TOKEN", "test-token")
    from orca import auth, config
    from orca.db import session
    config.settings.__init__()
    auth.reset_token_cache()
    session.reset_engine()
    from orca.main import app
    with TestClient(app) as c:
        c.headers["Authorization"] = "Bearer test-token"
        yield c
