"""课堂独立数据库：不连接主项目，不需要 PostgreSQL 或模型服务。"""
import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


def make_database(database_url: str | None = None):
    # 默认库在本代码包旁边，与主项目业务库隔离。演示脚本另用临时数据库。
    default_file = Path(__file__).resolve().parent / "classroom.sqlite3"
    url = database_url or os.environ.get("CLASSROOM_DB_URL") or f"sqlite:///{default_file}"
    if not url.startswith("sqlite:///"):
        raise ValueError("课堂程序只接受 sqlite:/// 文件库，避免连接其他业务数据库")
    engine = create_engine(url, connect_args={"check_same_thread": False})
    # 每个 HTTP 请求有自己的 Session；不用进程全局 Session。
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    return engine, factory
