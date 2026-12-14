import os
import shutil
import tempfile
from pathlib import Path
import pytest

# Each test session owns an isolated database, never touches personal data.
test_root = Path(__file__).resolve().parents[2] / 'data' / 'tests'
test_root.mkdir(parents=True, exist_ok=True)
test_dir = tempfile.mkdtemp(prefix='run-', dir=test_root)
os.environ['PULSERADAR_DATA_DIR'] = test_dir

# Tests use the shared default timezone, whatever config/app.local.yaml sets on this machine.
from app.settings import CONFIG
CONFIG['app']['timezone'] = 'Asia/Shanghai'

def pytest_sessionfinish(session, exitstatus):
    # Release SQLite handles first; Windows refuses to delete open files.
    from app.db import engine
    engine.dispose()
    shutil.rmtree(test_dir, ignore_errors=True)

@pytest.fixture(autouse=True)
def database():
    from app.db import engine, initialize
    from app.models import Base
    Base.metadata.drop_all(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql('DROP TABLE IF EXISTS alembic_version')
    initialize()
    yield

@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from app.main import app
    # Worker is tested explicitly; no concurrent background work in API tests.
    # The real loopback address: the local_only guard admits nothing else, test hosts included.
    return TestClient(app, base_url='http://127.0.0.1:8765')

@pytest.fixture(autouse=True)
def public_dns_default(monkeypatch):
    # Feed fetches check every hop's addresses (sources.resolved_public); tests never touch real DNS.
    from app import sources
    async def resolve(host, port):
        return ['93.184.215.14']
    monkeypatch.setattr(sources, 'resolve', resolve)
