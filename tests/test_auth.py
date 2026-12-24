import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app import auth


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(auth.settings, "api_key", "test-key")

    app = FastAPI(dependencies=[Depends(auth.require_api_key)])

    @app.get("/health")
    def health():
        return {"status": "healthy"}

    @app.get("/documents")
    def documents():
        return []

    return TestClient(app)


def test_health_is_public(client):
    assert client.get("/health").status_code == 200


@pytest.mark.parametrize(
    "headers",
    [{}, {"X-API-Key": ""}, {"X-API-Key": "wrong"}, {"X-API-Key": "test-key2"}]
)
def test_missing_or_wrong_key_is_rejected(client, headers):
    assert client.get("/documents", headers=headers).status_code == 401


def test_correct_key_is_accepted(client):
    response = client.get("/documents", headers={"X-API-Key": "test-key"})

    assert response.status_code == 200


def test_unset_key_rejects_everything(client, monkeypatch):
    monkeypatch.setattr(auth.settings, "api_key", None)

    assert client.get("/documents", headers={"X-API-Key": ""}).status_code == 401

    with pytest.raises(RuntimeError, match="API_KEY"):
        auth.ensure_api_key_configured()
