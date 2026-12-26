"""接口级测试：每项使用独立临时文件库，不依赖主项目。"""
import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from classroom_app import create_app

ROOT = Path(__file__).resolve().parents[1]
BODY = json.loads((ROOT / "inputs/printer.json").read_text())
A = {"X-Demo-User": "employee_a"}
B = {"X-Demo-User": "employee_b"}
URL = "/api/v1/procurements"


@pytest.fixture
def client(tmp_path):
    app = create_app(f"sqlite:///{tmp_path / 'test.sqlite3'}")
    with TestClient(app) as c:
        yield c


def test_create_and_read(client):
    response = client.post(URL, json=BODY, headers=A)
    assert response.status_code == 201
    row = response.json()
    assert (row["status"], row["version"], row["requester_id"]) == ("DRAFT", 0, "employee_a")
    assert row["total_budget"] == "35000.00"
    assert client.get(f"{URL}/{row['id']}", headers=A).json() == row


@pytest.mark.parametrize("change", [
    {"quantity": 0}, {"quantity": -1}, {"quantity": True},
    {"quantity": "10"}, {"purpose": "   "}, {"unit_price_limit": "1.001"},
    {"unit_price_limit": "NaN"}, {"requester_id": "employee_b"},
    {"status": "APPROVED"}, {"quantity": 100_000, "unit_price_limit": "999999999999.99"},
])
def test_invalid_inputs_do_not_write(client, change):
    response = client.post(URL, json={**BODY, **change}, headers=A)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert client.get(URL, headers=A).json()["total"] == 0


def test_budget_is_recomputed(client):
    result = client.post(URL, json={**BODY, "total_budget": "1.00"}, headers=A)
    assert result.status_code == 201
    assert result.json()["total_budget"] == "35000.00"


def test_changed_exercise_input(client):
    body = json.loads((ROOT / "inputs/exercise_12.json").read_text())
    result = client.post(URL, json=body, headers=A)
    assert result.status_code == 201
    assert result.json()["total_budget"] == "33600.00"


def test_small_decimal(client):
    result = client.post(URL, json={**BODY, "quantity": 3, "unit_price_limit": "0.10"}, headers=A)
    assert result.json()["total_budget"] == "0.30"


def test_identity_and_ownership(client):
    assert client.post(URL, json=BODY).status_code == 401
    assert client.get(URL, headers={"X-Demo-User": "not-a-user"}).status_code == 401
    row = client.post(URL, json=BODY, headers=A).json()
    assert client.get(f"{URL}/{row['id']}", headers=B).status_code == 403
    assert client.get(URL, headers=B).json()["total"] == 0


def test_not_found_and_invalid_uuid(client):
    assert client.get(f"{URL}/{uuid4()}", headers=A).status_code == 404
    assert client.get(f"{URL}/not-a-uuid", headers=A).status_code == 400


def test_pagination_filters_identity_first(client):
    for _ in range(3):
        assert client.post(URL, json=BODY, headers=A).status_code == 201
    client.post(URL, json=BODY, headers=B)
    first = client.get(URL, params={"page": 1, "page_size": 2}, headers=A).json()
    second = client.get(URL, params={"page": 2, "page_size": 2}, headers=A).json()
    assert first["total"] == second["total"] == 3
    assert len(first["items"]) == 2 and len(second["items"]) == 1
    assert not ({r["id"] for r in first["items"]} & {r["id"] for r in second["items"]})


def test_file_database_survives_new_application(tmp_path):
    url = f"sqlite:///{tmp_path / 'persist.sqlite3'}"
    with TestClient(create_app(url)) as first:
        row = first.post(URL, json=BODY, headers=A).json()
    with TestClient(create_app(url)) as second:
        result = second.get(f"{URL}/{row['id']}", headers=A)
        assert result.status_code == 200
        assert result.json()["total_budget"] == "35000.00"
