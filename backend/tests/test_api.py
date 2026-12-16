from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_endpoint(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "NEXTRADE AI"


def test_instruments_are_seeded(client: TestClient) -> None:
    response = client.get("/api/v1/instruments")
    assert response.status_code == 200
    instruments = response.json()["instruments"]
    assert len(instruments) >= 10
    symbols = {row["symbol"] for row in instruments}
    assert {"AAPL", "NVDA", "SPY", "BTC-USD"}.issubset(symbols)


def test_unknown_instrument_returns_404(client: TestClient) -> None:
    response = client.get("/api/v1/instruments/NOT-A-TICKER")
    assert response.status_code == 404


def test_agents_are_seeded(client: TestClient) -> None:
    response = client.get("/api/v1/agents")
    assert response.status_code == 200
    agents = response.json()["agents"]
    assert len(agents) == 20
    assert all(agent["mode"] in {"FAST", "DEEP"} for agent in agents)


def test_strategies_are_seeded(client: TestClient) -> None:
    response = client.get("/api/v1/strategies")
    assert response.status_code == 200
    strategies = response.json()["strategies"]
    assert len(strategies) >= 9
    slugs = {strategy["slug"] for strategy in strategies}
    assert "ema-crossover" in slugs
    assert all(strategy["versions"] for strategy in strategies)


def test_risk_status_shape(client: TestClient) -> None:
    response = client.get("/api/v1/risk/status")
    assert response.status_code == 200
    body = response.json()
    assert "limits" in body and "current" in body
    assert body["limits"]["max_risk_per_trade_pct"] > 0
    assert body["current"]["equity"] > 0
    assert body["halted"] in {True, False}


def test_settings_never_return_secrets(client: TestClient) -> None:
    response = client.get("/api/v1/settings")
    assert response.status_code == 200
    body = response.json()
    assert body["ollama_model"]
    assert body["environment"]["live_broker"] is False
    assert body["environment"]["fake_live_data"] is False
    assert "provider_key_yahoo" not in body


def test_audit_endpoint_is_read_only(client: TestClient) -> None:
    response = client.get("/api/v1/audit?limit=5")
    assert response.status_code == 200
    assert "records" in response.json()


def test_paper_trade_rejects_unapproved_signal(client: TestClient) -> None:
    response = client.post("/api/v1/signals/999999/paper-trade", json={"confirm_simulation": True})
    assert response.status_code == 404


def test_order_requires_simulation_confirmation(client: TestClient) -> None:
    response = client.post(
        "/api/v1/orders",
        json={"symbol": "AAPL", "side": "BUY", "quantity": 1, "confirm_simulation": False},
    )
    assert response.status_code == 400


def test_orders_are_blocked_on_demo_prices(client: TestClient) -> None:
    response = client.post("/api/v1/orders", json={"symbol": "AAPL", "side": "BUY", "quantity": 1})
    assert response.status_code == 503
    assert "DEMO" in response.json()["detail"]
