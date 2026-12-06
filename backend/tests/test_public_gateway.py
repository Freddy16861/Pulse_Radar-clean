import httpx
import pytest
from fastapi.testclient import TestClient
from app.public_gateway import app


@pytest.fixture
def public_client():
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize('method', ['POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'])
@pytest.mark.parametrize('path', ['/api/scans', '/api/translate', '/api/backup', '/api/events/one/feedback', '/api/topics', '/api/topics/one/verdict'])
def test_mutations_never_reach_backend(public_client, method, path):
    assert public_client.request(method, path, headers={'Host': 'localhost', 'X-HTTP-Method-Override': 'GET'}).status_code == 403


@pytest.mark.parametrize('path', ['/api/tasks', '/api/sources', '/api/profiles', '/api/diagnostics', '/docs', '/openapi.json', '/assets/../../config/app.yaml', '/api/events/one/cluster', '/api/topics/one/verdict'])
def test_private_paths_blocked(public_client, path):
    assert public_client.get(path).status_code == 404


def test_proxy_uses_fixed_origin_and_redacts(public_client):
    def upstream(request):
        assert str(request.url) == 'http://127.0.0.1:8765/api/events?q=test'
        assert 'cookie' not in request.headers
        assert 'origin' not in request.headers
        return httpx.Response(200, json={'model_name': 'private-runtime', 'items': [{'title': 'hello', 'model': 'private-model', 'feedback': [{'note': 'private', 'action': 'saved'}]}]})
    with httpx.Client(transport=httpx.MockTransport(upstream), base_url='http://127.0.0.1:8765') as sync:
        class Upstream:
            async def get(self, *args, **kwargs):
                return sync.get(*args, **kwargs)
        app.state.upstream = Upstream()
        result = public_client.get('/api/events?q=test', headers={'Cookie': 'secret=1', 'Origin': 'https://example.com'})
        assert result.status_code == 200
        assert result.json() == {'items': [{'title': 'hello', 'feedback': [{'action': 'saved'}]}]}


def test_html_marker_and_assets(public_client, tmp_path, monkeypatch):
    from app import public_gateway
    (tmp_path / 'index.html').write_text('<html><head></head><body></body></html>', encoding='utf-8')
    monkeypatch.setattr(public_gateway, 'DIST', tmp_path)
    assert 'pulseradar-access' in public_client.get('/').text
    assert public_client.get('/config/app.yaml').status_code == 404
