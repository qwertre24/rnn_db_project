"""FastAPI 接口层：把数据库里的检测结果、告警、指标暴露成前端可用的 JSON。

启动：uvicorn api.app:app --host 0.0.0.0 --port 8000
访问：http://localhost:8000/          看板页面
      http://localhost:8000/docs    自动生成的接口文档（Swagger）
"""
from __future__ import annotations

import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config                                          # noqa: E402
from db import db as dao                               # noqa: E402

WEB_DIR = ROOT / "web"
app = FastAPI(title="设备日志异常检测系统", version="1.0")


def data_anchor() -> str | None:
    """数据最后时刻。所有"最近 N 小时"都以它为基准，而不是墙上时钟——
    否则服务停机后回放、或隔天演示时，看板会显示"近 24h 无数据"。"""
    row = dao.query_one("SELECT MAX(window_end) AS t FROM feature_window")
    return row["t"] if row and row["t"] else None
if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

# ------------------------------------------------------------------ 页面
@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (WEB_DIR / "index.html").read_text(encoding="utf-8")


# ------------------------------------------------------------------ 概览
@app.get("/api/summary")
def summary() -> dict:
    dev = dao.query_one("SELECT COUNT(*) AS n FROM device")["n"]
    win = dao.query_one("SELECT COUNT(*) AS n FROM feature_window")["n"]
    an = dao.query_one("SELECT COUNT(*) AS n FROM anomaly")["n"]
    flagged = dao.query_one("SELECT COUNT(*) AS n FROM anomaly WHERE is_anomaly=1")["n"]
    anchor = data_anchor()
    if config.DB_TYPE == "mysql":
        flagged_24h = dao.query_one(
            "SELECT COUNT(*) AS n FROM anomaly WHERE is_anomaly=1 "
            "AND window_start >= DATE_SUB(COALESCE(%s, NOW()), INTERVAL 1 DAY)",
            (anchor,))["n"]
    else:
        flagged_24h = dao.query_one(
            "SELECT COUNT(*) AS n FROM anomaly WHERE is_anomaly=1 "
            "AND window_start >= datetime(COALESCE(?, datetime('now','localtime')), '-1 day')",
            (anchor,))["n"]
    alarm = dao.query("SELECT status, COUNT(*) AS n FROM alert GROUP BY status")
    alarm_map = {a["status"]: a["n"] for a in alarm}
    run = dao.query_one("SELECT model_name, val_f1, val_auc, threshold, trained_at "
                        "FROM model_run ORDER BY val_f1 DESC, run_id DESC LIMIT 1")
    latest = dao.query_one("SELECT MAX(window_end) AS t FROM feature_window")
    return {
        "devices": dev, "windows": win, "anomaly_records": an, "flagged": flagged,
        "flagged_24h": flagged_24h,
        "flag_ratio": round(flagged / an, 4) if an else 0,
        "alerts": {"pending": alarm_map.get("pending", 0), "ack": alarm_map.get("ack", 0),
                   "closed": alarm_map.get("closed", 0),
                   "total": sum(alarm_map.values())},
        "model": run or {},
        "data_until": (latest or {}).get("t"),
    }


@app.get("/api/devices")
def devices() -> list[dict]:
    return dao.query("SELECT * FROM v_device_health ORDER BY health_score ASC")


@app.get("/api/devices/{device_id}/curve")
def device_curve(device_id: str, hours: int = Query(24, ge=1, le=720)) -> dict:
    anchor = data_anchor()
    if config.DB_TYPE == "mysql":
        cond = f"DATE_SUB(COALESCE(%s, NOW()), INTERVAL {int(hours)} HOUR)"
    else:
        cond = f"datetime(COALESCE(?, datetime('now','localtime')), '-{int(hours)} hour')"
    rows = dao.query(
        f"SELECT ts, cpu_pct, mem_pct, temp_c, net_kbps, fault_type FROM sensor_reading "
        f"WHERE device_id = {_ph()} AND ts >= {cond} ORDER BY ts",
        (device_id, anchor),
    )
    marks = dao.query(
        f"SELECT window_start, score, is_anomaly, true_label FROM anomaly "
        f"WHERE device_id = {_ph()} AND is_anomaly = 1 AND window_start >= {cond} "
        f"ORDER BY window_start",
        (device_id, anchor),
    )
    if not rows:
        raise HTTPException(404, f"设备 {device_id} 在最近 {hours} 小时无数据")
    return {"device_id": device_id, "hours": hours,
            "points": rows, "anomaly_marks": marks,
            "peak": {"cpu": max(r["cpu_pct"] or 0 for r in rows),
                     "mem": max(r["mem_pct"] or 0 for r in rows),
                     "temp": max(r["temp_c"] or 0 for r in rows)}}


@app.get("/api/anomalies")
def anomalies(limit: int = Query(30, ge=1, le=500), device: str | None = None,
              only_flag: bool = True) -> list[dict]:
    cond = ["1 = 1"]
    params: list = []
    if only_flag:
        cond.append("is_anomaly = 1")
    if device:
        cond.append(f"device_id = {_ph()}")
        params.append(device)
    return dao.query(
        f"SELECT a.anomaly_id, a.device_id, d.device_name, a.window_start, "
        f"ROUND(a.score,3) AS score, ROUND(a.threshold,3) AS threshold, "
        f"ROUND(a.score / NULLIF(a.threshold,0), 2) AS ratio, a.true_label, a.near_fault "
        f"FROM anomaly a JOIN device d ON d.device_id = a.device_id "
        f"WHERE {' AND '.join(cond)} ORDER BY a.score DESC LIMIT {limit}",
        params,
    )


@app.get("/api/alerts")
def alerts(status: str = "pending", limit: int = Query(50, ge=1, le=500)) -> list[dict]:
    if status == "pending":
        return dao.query(f"SELECT * FROM v_pending_alert LIMIT {limit}")
    return dao.query(
        f"SELECT al.alert_id, al.device_id, d.device_name, al.severity, al.status, "
        f"al.created_at, al.ack_by, al.closed_at, al.remark "
        f"FROM alert al JOIN device d ON d.device_id = al.device_id "
        f"WHERE al.status = {_ph()} ORDER BY al.created_at DESC LIMIT {limit}",
        (status,),
    )


@app.post("/api/alerts/{alert_id}/ack")
def ack_alert(alert_id: int, operator: str = "值班人员") -> dict:
    row = dao.query_one(f"SELECT * FROM alert WHERE alert_id = {_ph()}", (alert_id,))
    if not row:
        raise HTTPException(404, "告警不存在")
    if row["status"] != "pending":
        raise HTTPException(400, f"当前状态为 {row['status']}，只有 pending 可以接单")
    dao.execute(f"UPDATE alert SET status='ack', ack_by={_ph()} WHERE alert_id={_ph()}",
                (operator, alert_id))
    return {"ok": True, "alert_id": alert_id, "status": "ack"}


@app.post("/api/alerts/{alert_id}/close")
def close_alert(alert_id: int, action: str = "现场排查，设备恢复正常",
                engineer: str = "值班人员", cost_minutes: int = 15) -> dict:
    row = dao.query_one(f"SELECT * FROM alert WHERE alert_id = {_ph()}", (alert_id,))
    if not row:
        raise HTTPException(404, "告警不存在")
    # 插入处理记录后，触发器 trg_maintenance_close_alert 会自动把告警关闭
    dao.execute(
        f"INSERT INTO maintenance_record (device_id, alert_id, engineer, action, "
        f"cost_minutes, result) VALUES ({_ph()},{_ph()},{_ph()},{_ph()},{_ph()},'resolved')",
        (row["device_id"], alert_id, engineer, action, cost_minutes),
    )
    st = dao.query_one(f"SELECT status, closed_at FROM alert WHERE alert_id={_ph()}",
                       (alert_id,))
    return {"ok": True, "alert_id": alert_id, **st}


@app.get("/api/stats/daily")
def stats_daily(limit: int = Query(14, ge=1, le=60)) -> list[dict]:
    rows = dao.query(f"SELECT * FROM v_detect_daily ORDER BY day DESC LIMIT {limit}")
    for r in rows:
        r["precision"] = round(r["tp"] / (r["tp"] + r["fp"]), 3) if (r["tp"] + r["fp"]) else 0
        r["recall"] = round(r["tp"] / (r["tp"] + r["fn"]), 3) if (r["tp"] + r["fn"]) else 0
    return list(reversed(rows))


@app.get("/api/models")
def models() -> list[dict]:
    return dao.query(
        "SELECT run_id, model_name, model_type, seq_len, hidden_dim, train_loss, "
        "ROUND(threshold,3) AS threshold, val_f1, val_auc, trained_at "
        "FROM model_run ORDER BY run_id"
    )


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "db": config.DB_TYPE}


def _ph() -> str:
    return "%s" if config.DB_TYPE == "mysql" else "?"


@app.get("/favicon.ico")
def favicon():
    return FileResponse(WEB_DIR / "favicon.svg", media_type="image/svg+xml")
