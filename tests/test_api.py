import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from store.api import Settings, create_app

CUSTOMER = "test-customer-token-" + "a" * 32
STOCK = "test-stock-token-" + "b" * 32
AUTH = {"Authorization": f"Bearer {CUSTOMER}"}


@pytest.fixture
def config(tmp_path):
    return Settings(tmp_path / "store.sqlite3", CUSTOMER, STOCK)


@pytest.fixture
def client(config):
    with TestClient(create_app(config)) as value:
        yield value


def test_seed_is_exact_and_survives_restart(config):
    with TestClient(create_app(config)) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
    with sqlite3.connect(config.database) as db:
        assert db.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 10
        assert db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 10
        db.execute("UPDATE products SET stock = 31 WHERE id = 'p_001'")
    with TestClient(create_app(config)) as client:
        assert client.get("/v1/products/p_001/stock", headers=AUTH).json()["stock"] == 31
    with sqlite3.connect(config.database) as db:
        assert db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 10


@pytest.mark.parametrize(
    "id,stock",
    [
        ("p_001", 12),
        ("p_002", 0),
        ("p_003", 4),
        ("p_004", 28),
        ("p_005", 7),
        ("p_006", 18),
        ("p_007", 3),
        ("p_008", 0),
        ("p_009", 15),
        ("p_010", 6),
    ],
)
def test_stock(client, id, stock):
    response = client.get(f"/v1/products/{id}/stock", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["stock"] == stock
    assert response.json()["available"] == (stock > 0)
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    "id,status",
    [
        ("o_001", "processing"),
        ("o_002", "packed"),
        ("o_003", "shipped"),
        ("o_004", "delivered"),
        ("o_005", "cancelled"),
    ],
)
def test_owned_order(client, id, status):
    response = client.get(f"/v1/orders/{id}/status", headers=AUTH)
    assert response.status_code == 200
    assert response.json() == {"order_id": id, "status": status}


@pytest.mark.parametrize(
    "path,code",
    [
        ("/v1/products/p_999/stock", "product_not_found"),
        ("/v1/orders/o_999/status", "order_not_found"),
        ("/v1/orders/o_006/status", "order_not_found"),
    ],
)
def test_unknown_and_unowned_records(client, path, code):
    response = client.get(path, headers=AUTH)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == code
    assert "customer" not in response.text


@pytest.mark.parametrize(
    "path",
    [
        "/v1/products/abc/stock",
        "/v1/products/p_1/stock",
        "/v1/products/p_0001/stock",
        "/v1/products/p_%D9%A0%D9%A0%D9%A1/stock",
        "/v1/orders/p_001/status",
        "/v1/orders/o_001%27%20OR%201%3D1/status",
    ],
)
def test_invalid_ids(client, path):
    response = client.get(path, headers=AUTH)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_id"
    assert "OR 1=1" not in response.text


@pytest.mark.parametrize("authorization", [None, "Bearer wrong", "Basic abc", "Bearer"])
def test_authentication(client, authorization):
    response = client.get(
        "/v1/products/p_001/stock",
        headers=({"Authorization": authorization} if authorization else {}),
    )
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "unauthorized"


def test_scope_cannot_be_overridden(client):
    auth = {"Authorization": f"Bearer {STOCK}", "X-Customer-Id": "c_001"}
    assert client.get("/v1/products/p_001/stock", headers=auth).status_code == 200
    response = client.get("/v1/orders/o_001/status?customer_id=c_001", headers=auth)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_owner_cannot_be_overridden(client):
    response = client.get(
        "/v1/orders/o_006/status?customer_id=c_002", headers={**AUTH, "X-Customer-Id": "c_002"}
    )
    assert response.status_code == 404


def test_storage_failure_is_safe(client, config):
    config.database.rename(config.database.with_suffix(".moved"))
    response = client.get("/v1/products/p_001/stock", headers=AUTH)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "service_unavailable"
    assert response.headers["Retry-After"] == "5"
    assert str(config.database) not in response.text
    assert not config.database.exists()


def test_methods_are_read_only(client):
    assert (
        client.post("/v1/products/p_001/stock", headers=AUTH, json={"stock": 0}).status_code == 405
    )
    assert client.get("/v1/products/p_001/stock", headers=AUTH).json()["stock"] == 12


@pytest.mark.parametrize("customer,stock", [("", STOCK), (CUSTOMER, "short"), (CUSTOMER, CUSTOMER)])
def test_configuration_fails_closed(customer, stock):
    with pytest.raises(ValueError):
        Settings(Path("unused.sqlite3"), customer, stock)


def test_openapi_describes_two_authenticated_operations(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert len(paths) == 2
    assert {operation["get"]["operationId"] for operation in paths.values()} == {
        "get_stock",
        "get_order_status",
    }
    assert all(operation["get"]["security"] for operation in paths.values())


@pytest.mark.parametrize("token", ["a" * 31, "a" * 129, "a " * 32, "é" * 32, " " * 40])
def test_invalid_credential_configuration(token):
    with pytest.raises(ValueError):
        Settings(Path("unused.sqlite3"), token, STOCK)


@pytest.mark.parametrize(
    "path,statuses",
    [
        ("/v1/products/{product_id}/stock", ["401", "404", "422", "503"]),
        ("/v1/orders/{order_id}/status", ["401", "403", "404", "422", "503"]),
    ],
)
def test_openapi_describes_error_bodies(client, path, statuses):
    document = client.get("/openapi.json").json()
    schemas = document["components"]["schemas"]
    for status in statuses:
        body = document["paths"][path]["get"]["responses"][status]["content"]
        response = body["application/json"]["schema"]
        response_schema = schemas[response["$ref"].rsplit("/", 1)[1]]
        assert "error" in response_schema["required"]
        detail = response_schema["properties"]["error"]
        error_schema = schemas[detail["$ref"].rsplit("/", 1)[1]]
        assert {"code", "message"} <= set(error_schema["required"])
        assert error_schema["properties"]["code"]["type"] == "string"
        assert error_schema["properties"]["message"]["type"] == "string"
