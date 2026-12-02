"""接口自测：不起服务、不占端口，直接调用 FastAPI 应用（TestClient）。

用途：
  1. 提交前自检接口是否都通，避免演示时才发现 500；
  2. 作为"接口测试"交付物，答辩时可以现场跑一遍。

用法：python -m scripts.test_api
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from api.app import app  # noqa: E402

client = TestClient(app)
FAIL = 0


def check(name: str, url: str, validate=None) -> None:
    global FAIL
    r = client.get(url)
    ok = r.status_code == 200
    detail = ""
    if ok and validate:
        try:
            payload = r.json()
            detail = validate(payload)
        except Exception as e:               # noqa: BLE001
            ok, detail = False, f"校验失败: {e}"
    elif not ok:
        detail = f"HTTP {r.status_code} {r.text[:120]}"
    print(f"{'PASS' if ok else 'FAIL'}  {name:22s} {url}   {detail}")
    if not ok:
        global FAIL_COUNT
        FAIL_COUNT += 1


FAIL_COUNT = 0

check("健康检查", "/api/health", lambda d: f"db={d['db']}")
check("总览", "/api/summary",
      lambda d: f"设备{d['devices']} 窗口{d['windows']} 待处理{d['alerts']['pending']} 模型{d['model'].get('model_name')}")
check("设备健康", "/api/devices", lambda d: f"{len(d)} 台，首位 {d[0]['device_id']} 健康分 {d[0]['health_score']}")
check("设备曲线", "/api/devices/SRV-A01/curve?hours=24",
      lambda d: f"{len(d['points'])} 点 / {len(d['anomaly_marks'])} 个异常标记")
check("异常列表", "/api/anomalies?limit=5", lambda d: f"{len(d)} 条，最高分 {d[0]['score']}")
check("待处理告警", "/api/alerts?status=pending&limit=5", lambda d: f"{len(d)} 条")
check("已闭环告警", "/api/alerts?status=closed&limit=5", lambda d: f"{len(d)} 条")
check("逐日效果", "/api/stats/daily?limit=7", lambda d: f"{len(d)} 天，最后一天 {d[-1]['day']}")
check("模型批次", "/api/models", lambda d: f"{len(d)} 个批次")
# 页面返回 HTML，不走 JSON 校验
r = client.get("/")
ok = r.status_code == 200 and "运维看板" in r.text
print(f"{'PASS' if ok else 'FAIL'}  {'看板页面':20s} /   HTML 长度 {len(r.text)}")
if not ok:
    FAIL_COUNT += 1

# 写接口：接单 -> 处理完成（选一条待处理告警）
pending = client.get("/api/alerts?status=pending&limit=1").json()
if pending:
    aid = pending[0]["alert_id"]
    r1 = client.post(f"/api/alerts/{aid}/ack")
    print(f"{'PASS' if r1.status_code == 200 else 'FAIL'}  {'接单':20s} /api/alerts/{aid}/ack   {r1.json()}")
    r2 = client.post(f"/api/alerts/{aid}/close")
    print(f"{'PASS' if r2.status_code == 200 else 'FAIL'}  {'处理完成':20s} /api/alerts/{aid}/close   {r2.json()}")
    if r2.status_code != 200:
        FAIL_COUNT += 1
else:
    print("SKIP  接单/处理完成：当前无待处理告警")

print(f"\n结果：{'全部通过' if FAIL_COUNT == 0 else f'{FAIL_COUNT} 项失败'}")
sys.exit(1 if FAIL_COUNT else 0)
