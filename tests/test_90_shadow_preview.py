from fastapi.testclient import TestClient
from scripts.preview_shadow import create_preview


def test_preview_uses_real_routes_and_readonly_synthetic_db():
    app = create_preview()
    with TestClient(app) as client:
        assert client.get('/preview-meta').json()['synthetic'] is True
        assert client.get('/status').json()['running'] is False
        structure = client.get('/api/shadow/structure',params={'symbol':'R_100'}).json()
        assert structure['pivots_count'] == 3
        assert structure['fvgs_count'] == 1
        confidence = client.get('/api/shadow/confidence').json()['entries'][0]
        assert confidence['calibrated'] is False
        assert 'SYNTHETIC' in confidence['decision_id']
        assert client.post('/start').status_code == 403
        assert client.get('/status').json()['running'] is False
        assert client.get('/api/shadow/confidence',params={'domain':'crypto'}).json()['entries'] == []
        assert client.get('/api/shadow/validation').json()['binary']['calibrated'] is False
        response=client.options('/status',headers={'Origin':'http://127.0.0.1:3000','Access-Control-Request-Method':'GET'})
        assert response.headers['access-control-allow-origin'] == 'http://127.0.0.1:3000'
