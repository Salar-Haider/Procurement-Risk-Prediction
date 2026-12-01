import json
from pathlib import Path

from fastapi.testclient import TestClient

from src.main import app

ROOT = Path(__file__).resolve().parents[1]


def test_health_endpoint():
    with TestClient(app) as client:
        response = client.get('/health')
        assert response.status_code == 200
        assert response.json()['status'] == 'ok'


def test_prediction_endpoint():
    payload = json.loads((ROOT / 'examples' / 'sample_request.json').read_text(encoding='utf-8'))
    with TestClient(app) as client:
        response = client.post('/predict', json=payload)
        assert response.status_code == 200
        result = response.json()
        assert 0 <= result['risk_score'] <= 100
        assert result['risk_level'] in {'Low', 'Medium', 'High'}


def test_what_if_endpoint():
    payload = json.loads((ROOT / 'examples' / 'sample_request.json').read_text(encoding='utf-8'))
    request_body = {
        'purchase_order': payload,
        'scenario': {
            'additional_lead_time_days': 20,
            'add_penalty_clause': True,
        },
    }
    with TestClient(app) as client:
        response = client.post('/predict/what-if', json=request_body)
        assert response.status_code == 200
        assert 'baseline' in response.json()
        assert 'adjusted' in response.json()
