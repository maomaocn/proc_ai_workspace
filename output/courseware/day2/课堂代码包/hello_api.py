"""第一节的完整最小程序。与主示例分开启动，不需要数据库。"""
from fastapi import FastAPI

app = FastAPI(title="第一节：认识路由")


@app.get("/healthz")
def health():
    return {"status": "ok"}


@app.get("/hello/{name}")
def hello(name: str, repeat: int = 1):
    return {"name": name, "repeat": repeat, "message": f"你好，{name}"}
