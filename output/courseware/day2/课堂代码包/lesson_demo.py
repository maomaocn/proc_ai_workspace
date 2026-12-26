"""一条命令启动自己的真实 HTTP 子进程，验证后停止它；不占用固定端口。"""
import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parent


def missing_dependencies():
    try:
        import fastapi, pydantic, sqlalchemy, uvicorn, httpx
    except ImportError as exc:
        print(f"缺少课堂依赖：{exc}\n当前解释器：{sys.executable}", file=sys.stderr)
        print(f'请在同一个环境运行："{sys.executable}" -m pip install -r requirements.txt', file=sys.stderr)
        return True
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="results/last_run.json")
    args = parser.parse_args()
    if missing_dependencies():
        return 2
    import httpx

    records = []
    headers_a = {"X-Demo-User": "employee_a"}
    headers_b = {"X-Demo-User": "employee_b"}
    body = json.loads((ROOT / "inputs/printer.json").read_text())
    exercise = json.loads((ROOT / "inputs/exercise_12.json").read_text())
    child = None

    with tempfile.TemporaryDirectory(prefix="proc-day2-") as folder:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        env = {**os.environ, "CLASSROOM_DB_URL": f"sqlite:///{Path(folder) / 'demo.sqlite3'}",
               "PYTHONDONTWRITEBYTECODE": "1"}
        log_path = Path(folder) / "server.log"

        def start():
            log = log_path.open("a")
            process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "classroom_app:app", "--host", "127.0.0.1",
                 "--port", str(port), "--log-level", "warning"],
                cwd=ROOT, env=env, stdout=log, stderr=log,
            )
            log.close()
            for _ in range(100):
                if process.poll() is not None:
                    break
                try:
                    if httpx.get(base + "/healthz", timeout=.5, trust_env=False).status_code == 200:
                        return process
                except httpx.HTTPError:
                    pass
                time.sleep(.1)
            if process.poll() is None:
                process.terminate(); process.wait(timeout=5)
            raise RuntimeError("课堂服务未启动。stderr/stdout：\n" + log_path.read_text())

        def stop(process):
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill(); process.wait(timeout=5)

        def record(name, response, expected, check=None):
            data = response.json()
            if response.status_code != expected or (check and not check(data)):
                raise AssertionError(f"{name}: HTTP {response.status_code}, body={data!r}")
            records.append({"case": name, "status": response.status_code, "body": data})
            budget = f"；total_budget={data['total_budget']}" if "total_budget" in data else ""
            print(f"PASS {name}: HTTP {response.status_code}{budget}")
            return data

        try:
            child = start()
            print(f"真实本地HTTP：{base}；身份为课堂模拟；数据库为独立临时文件")
            with httpx.Client(base_url=base, timeout=5, trust_env=False) as c:
                url = "/api/v1/procurements"
                row = record("正常创建", c.post(url, json=body, headers=headers_a), 201,
                             lambda d: d["total_budget"] == "35000.00" and d["status"] == "DRAFT")
                record("换题12台", c.post(url, json=exercise, headers=headers_a), 201,
                       lambda d: d["total_budget"] == "33600.00")
                record("小数金额", c.post(url, json={**body, "quantity": 3, "unit_price_limit": "0.10"}, headers=headers_a), 201,
                       lambda d: d["total_budget"] == "0.30")
                for name, change in [
                    ("数量为零", {"quantity": 0}), ("用途纯空白", {"purpose": "   "}),
                    ("伪造申请人", {"requester_id": "employee_b"}),
                    ("三位小数", {"unit_price_limit": "1.001"}), ("布尔数量", {"quantity": True}),
                ]:
                    record(name, c.post(url, json={**body, **change}, headers=headers_a), 400)
                record("未提供身份", c.post(url, json=body), 401)
                record("他人读取", c.get(f"{url}/{row['id']}", headers=headers_b), 403)
                record("不存在的记录", c.get(f"{url}/{uuid4()}", headers=headers_a), 404)
                record("本人列表与无效请求未写入", c.get(url, headers=headers_a), 200,
                       lambda d: d["total"] == 3 and len(d["items"]) == 3)
                record("他人列表隔离", c.get(url, headers=headers_b), 200, lambda d: d["total"] == 0)
            stop(child); child = None
            # 真正退出服务进程，再启动一个新进程，读取同一文件里的记录。
            child = start()
            response = httpx.get(f"{base}{url}/{row['id']}", headers=headers_a, timeout=5, trust_env=False)
            record("跨进程重启后读取", response, 200,
                   lambda d: d["id"] == row["id"] and d["total_budget"] == "35000.00")
            output = Path(args.output)
            if not output.is_absolute():
                output = ROOT / output
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps({"mode": "real_local_http", "identity": "simulated",
                                          "passed": len(records), "records": records}, ensure_ascii=False, indent=2))
            print(f"完成：{len(records)} 项验证；记录：{output}")
            return 0
        except Exception as exc:
            print(f"演示失败：{exc}\n当前解释器：{sys.executable}", file=sys.stderr)
            if log_path.exists():
                print("子程序 stderr/stdout：\n" + log_path.read_text(), file=sys.stderr)
            print("缺依赖时用同一解释器执行 python -m pip install -r requirements.txt", file=sys.stderr)
            return 1
        finally:
            stop(child)


if __name__ == "__main__":
    raise SystemExit(main())
