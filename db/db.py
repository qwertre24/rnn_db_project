"""数据库访问层：屏蔽 SQLite / MySQL 差异，其余脚本只调用这里。

教学要点：
1. 统一入口便于切换数据库，上层业务代码零改动（依赖倒置）；
2. 所有写操作走事务，避免半截数据；
3. 查询结果统一转为 dict 列表，方便 pandas / FastAPI 直接使用。
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable

import config


def _connect():
    if config.DB_TYPE == "mysql":
        import pymysql
        from pymysql.cursors import DictCursor
        return pymysql.connect(cursorclass=DictCursor, autocommit=False, **config.MYSQL_CONF)

    conn = sqlite3.connect(config.SQLITE_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def get_conn():
    """with get_conn() as conn: ...  正常结束提交，异常回滚。"""
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query(sql: str, params: Iterable[Any] | None = None) -> list[dict]:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(sql, tuple(params or ()))
        rows = cur.fetchall()
        return [dict(r) for r in rows]


def query_one(sql: str, params: Iterable[Any] | None = None) -> dict | None:
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: Iterable[Any] | None = None) -> int:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(sql, tuple(params or ()))
        return cur.lastrowid if hasattr(cur, "lastrowid") else 0


def executemany(sql: str, seq_params: list[Iterable[Any]]) -> int:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.executemany(sql, [tuple(p) for p in seq_params])
        return cur.rowcount


def run_script(path: str | Path) -> None:
    """执行 .sql 脚本（SQLite 版；MySQL 版请用 mysql 命令行导入）。"""
    text = Path(path).read_text(encoding="utf-8")
    with get_conn() as conn:
        if config.DB_TYPE == "mysql":
            for stmt in [s.strip() for s in text.split(";") if s.strip()]:
                conn.cursor().execute(stmt)
        else:
            conn.executescript(text)


def table_count(table: str) -> int:
    return query_one(f"SELECT COUNT(*) AS n FROM {table}")["n"]  # noqa: S608
