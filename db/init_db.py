"""初始化数据库：建表 → 写入设备台账 → 自检对象是否齐全。

用法：
    python -m db.init_db            # 使用 SQLite（默认）
    DB_TYPE=mysql python -m db.init_db   # 使用 MySQL（需先用 mysql 命令导入 schema_mysql.sql）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from db import db as dao

DEVICES = [
    # device_id, name, type, location, ip, status
    ("SRV-A01", "应用服务器-01", "server", "重庆綦江机房 A 排 03 柜", "10.20.1.11", "online"),
    ("SRV-A02", "应用服务器-02", "server", "重庆綦江机房 A 排 03 柜", "10.20.1.12", "online"),
    ("SRV-A03", "缓存服务器-03", "server", "重庆綦江机房 A 排 04 柜", "10.20.1.13", "online"),
    ("DB-B01", "数据库服务器-01", "server", "重庆綦江机房 B 排 01 柜", "10.20.2.21", "online"),
    ("GW-C01", "核心网关", "gateway", "重庆綦江机房 C 排 02 柜", "10.20.3.31", "online"),
    ("SEN-D01", "环境传感器-机房A", "sensor", "重庆綦江机房 A 排", "10.20.4.41", "online"),
]


def main() -> None:
    if config.DB_TYPE == "sqlite":
        if config.SQLITE_PATH.exists():
            print(f"[init] 复用已有库 {config.SQLITE_PATH}（脚本会先 DROP 重建）")
        dao.run_script(Path(__file__).parent / "schema_sqlite.sql")
        print(f"[init] SQLite 表结构已重建：{config.SQLITE_PATH}")
    else:
        print("[init] MySQL 模式：请先执行  mysql -u root -p < db/schema_mysql.sql")

    # 设备台账（幂等：先清空再插入）
    dao.execute("DELETE FROM device")
    dao.executemany(
        "INSERT INTO device (device_id, device_name, device_type, location, ip_addr, status) "
        "VALUES (%s, %s, %s, %s, %s, %s)" if config.DB_TYPE == "mysql"
        else "INSERT INTO device (device_id, device_name, device_type, location, ip_addr, status) "
             "VALUES (?, ?, ?, ?, ?, ?)",
        DEVICES,
    )
    print(f"[init] 设备台账写入 {len(DEVICES)} 条")

    # 自检
    tables = dao.query(
        "SELECT name, type FROM sqlite_master WHERE type IN ('table','view','trigger') "
        "AND name NOT LIKE 'sqlite_%' ORDER BY type, name"
        if config.DB_TYPE == "sqlite" else
        "SELECT table_name AS name, 'table' AS type FROM information_schema.tables "
        "WHERE table_schema = DATABASE() ORDER BY name"
    )
    by_type: dict[str, list[str]] = {}
    for t in tables:
        by_type.setdefault(t["type"], []).append(t["name"])
    for k, v in by_type.items():
        print(f"[init] {k:8s} {len(v):2d}: {', '.join(v)}")
    print(f"[init] 设备行数 = {dao.table_count('device')}")


if __name__ == "__main__":
    main()
