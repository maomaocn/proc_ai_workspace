from fastapi.testclient import TestClient
from hello_api import app


def test_minimal_health_and_parameters():
    with TestClient(app) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        assert client.get("/hello/小林", params={"repeat": 2}).json() == {
            "name": "小林", "repeat": 2, "message": "你好，小林"
        }


def test_minimal_app_retains_framework_default_validation_status():
    # hello_api 是最小示例，未注册主课堂程序的 400 映射。
    with TestClient(app) as client:
        assert client.get("/hello/小林?repeat=abc").status_code == 422
