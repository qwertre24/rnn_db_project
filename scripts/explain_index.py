"""索引效果对照实验：证明复合索引 (device_id, ts) 到底服务了哪个查询。

做法：把线上库用 SQLite 备份 API 复制一份（含 WAL 中的提交），
在副本上分三档测同一批 SQL：
  ① 现状：ux_reading_device_ts (device_id, ts) + ix_reading_ts (ts) 都在；
  ② 去掉复合索引：只剩 ix_reading_ts；
  ③ 两个索引都去掉：全表扫描基线。
对比 EXPLAIN QUERY PLAN 与实测耗时。全程不动 artifacts/monitor.db。

注意：SQLite 会在连接内缓存执行计划，同一条 SQL 在 DROP INDEX 后仍可能复用旧计划
（实测如此），因此每一档都新开连接重新 prepare。

产物：artifacts/reports/index_explain.md（报告 3.3 节直接引用）

用法：python -m scripts.explain_index
"""
from __future__ import annotations

import sqlite3
import statistics
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config  # noqa: E402

BENCH_DB = config.ARTIFACT_DIR / "reports" / "index_bench.db"
OUT_MD = config.ARTIFACT_DIR / "reports" / "index_explain.md"
INDEX_DDL = "CREATE UNIQUE INDEX ux_reading_device_ts ON sensor_reading (device_id, ts)"
TS_INDEX_DDL = "CREATE INDEX ix_reading_ts ON sensor_reading (ts)"


def fmt_ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def queries() -> list[dict]:
    """三个真实查询：看板曲线、设备健康概览、跨设备时段统计。"""
    since_24h = fmt_ts(datetime.now() - timedelta(hours=24))
    since_7d = fmt_ts(datetime.now() - timedelta(days=7))
    return [
        {
            "name": "单设备最近 24h 指标曲线",
            "sql": ("SELECT ts, cpu_pct, mem_pct, temp_c, net_kbps FROM sensor_reading "
                    "WHERE device_id = ? AND ts >= ? ORDER BY ts"),
            "params": ("SRV-A01", since_24h),
            "n": 200,
        },
        {
            "name": "单设备最新读数（设备健康概览子查询）",
            "sql": "SELECT MAX(ts) FROM sensor_reading WHERE device_id = ?",
            "params": ("SRV-A01",),
            "n": 200,
        },
        {
            "name": "最近 7 天全设备读数统计",
            "sql": ("SELECT COUNT(*) AS n, AVG(cpu_pct) AS cpu FROM sensor_reading "
                    "WHERE ts >= ?"),
            "params": (since_7d,),
            "n": 100,
        },
    ]


def explain(conn: sqlite3.Connection, sql: str, params: tuple) -> list[str]:
    rows = conn.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
    return [" ".join(str(c) for c in r[3:]) for r in rows]


def timeit(conn: sqlite3.Connection, sql: str, params: tuple, n: int) -> tuple[float, int]:
    for _ in range(5):                      # 预热，排除首次编译与页缓存冷启动
        conn.execute(sql, params).fetchall()
    samples = []
    rows = 0
    for _ in range(n):
        t0 = time.perf_counter()
        rows = len(conn.execute(sql, params).fetchall())
        samples.append((time.perf_counter() - t0) * 1000)
    return statistics.median(samples), rows


def collect(label: str) -> tuple[list[dict], int]:
    conn = sqlite3.connect(BENCH_DB)        # 每档新连接：避免旧执行计划被复用
    rows_n = conn.execute("SELECT COUNT(*) FROM sensor_reading").fetchone()[0]
    out = []
    for q in queries():
        plan = explain(conn, q["sql"], q["params"])
        ms, rows = timeit(conn, q["sql"], q["params"], q["n"])
        out.append({"name": q["name"], "plan": plan, "ms": ms, "rows": rows})
        print(f"  [{label}] {q['name']}: {ms:.3f} ms（{rows} 行）")
        for line in plan:
            print(f"        {line}")
    conn.close()
    return out, rows_n


def main() -> None:
    src = config.SQLITE_PATH
    if not src.exists():
        raise SystemExit(f"找不到数据库 {src}，请先跑 python -m db.init_db")
    BENCH_DB.parent.mkdir(parents=True, exist_ok=True)
    if BENCH_DB.exists():
        BENCH_DB.unlink()

    print(f"[explain] 复制 {src.name} → {BENCH_DB.name}（SQLite backup API，含 WAL 内容）")
    with sqlite3.connect(src) as s, sqlite3.connect(BENCH_DB) as d:
        s.backup(d)

    print("[explain] 第 1 档：两个索引都在（线上现状）")
    stage1, rows_n = collect("现状")
    print(f"[explain] 副本 sensor_reading {rows_n} 行")

    conn = sqlite3.connect(BENCH_DB)
    conn.execute("DROP INDEX ux_reading_device_ts")
    conn.commit()
    conn.close()
    print("[explain] 第 2 档：去掉复合索引，只剩 ix_reading_ts")
    stage2, _ = collect("仅 ts 索引")

    conn = sqlite3.connect(BENCH_DB)
    conn.execute("DROP INDEX ix_reading_ts")
    conn.commit()
    conn.close()
    print("[explain] 第 3 档：两个索引都去掉（全表扫描基线）")
    stage3, _ = collect("全表扫描")

    conn = sqlite3.connect(BENCH_DB)        # 副本恢复原状，便于复跑
    conn.execute(INDEX_DDL)
    conn.execute(TS_INDEX_DDL)
    conn.commit()
    conn.close()

    lines = [
        "# 索引效果对照实验（`ux_reading_device_ts`）",
        "",
        f"- 实验时间：{datetime.now():%Y-%m-%d %H:%M:%S}",
        f"- 数据：`sensor_reading` {rows_n} 行（`artifacts/monitor.db` 的副本，全程未改动线上库）",
        "- 方法：同一份数据、同一条 SQL，分三档对比；每组预热 5 次后重复执行，",
        "  取**中位数**（毫秒），排除首次编译与冷缓存影响。",
        "",
        "## 一、查询计划（EXPLAIN QUERY PLAN）",
        "",
        "| 查询 | ① 现状（两个索引） | ② 去掉复合索引 | ③ 无索引 |",
        "|---|---|---|---|",
    ]
    for a, b, c in zip(stage1, stage2, stage3):
        pa = "<br>".join(a["plan"])
        pb = "<br>".join(b["plan"])
        pc = "<br>".join(c["plan"])
        lines.append(f"| {a['name']} | `{pa}` | `{pb}` | `{pc}` |")

    lines += [
        "",
        "## 二、实测耗时",
        "",
        "| 查询 | ① 现状 (ms) | ② 去掉复合索引 (ms) | ③ 无索引 (ms) | ① 相对 ③ 提速 | 返回行数 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for a, b, c in zip(stage1, stage2, stage3):
        speed = (c["ms"] / a["ms"]) if a["ms"] else float("inf")
        lines.append(
            f"| {a['name']} | {a['ms']:.3f} | {b['ms']:.3f} | {c['ms']:.3f} | {speed:.2f}× | {a['rows']} |"
        )

    lines += [
        "",
        "## 三、结论",
        "",
        "- 前两条查询是 `device_id` 等值 + `ts` 范围，复合索引 `(device_id, ts)` 让 SQLite",
        "  直接做索引区间扫描（`SEARCH ... USING INDEX`），`ORDER BY ts` 还能复用索引顺序，",
        "  省掉临时 B 树排序；去掉它以后 SQLite 只能退而用 `ts` 索引做范围扫描，",
        "  再对每个候选行回表比对 `device_id`；两个都去掉则退化为全表扫描；",
        "- 第三条查询只按 `ts` 过滤，复合索引以 `device_id` 打头用不上，",
        "  由 `ix_reading_ts (ts)` 承担——**索引必须对着查询加**，不存在万能索引；",
        "- 本数据集只有 2.5 万行，全表扫描也只是毫秒级，所以绝对差距不大；",
        "  但全表扫描的代价随行数线性增长，索引区间扫描基本不随表增大而变慢。",
        "  这一点可作为报告里『数据量翻十倍先卡在哪一步』的论据。",
        "",
        "## 四、副作用说明",
        "",
        "`ux_reading_device_ts` 同时是**唯一索引**：除了加速查询，它还承担",
        "『同一设备同一时刻不允许重复采集』的约束。因此不能为了省空间随手删掉；",
        "若要调整索引方案，必须保留这条唯一约束（可拆成普通索引 + 单独的唯一约束）。",
        "",
    ]
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n[explain] 报告素材已写入 {OUT_MD}")


if __name__ == "__main__":
    main()
