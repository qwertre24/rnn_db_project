"""生成看板的离线快照 HTML（内联真实接口数据），用于截图归档与报告插图。

不启动端口：直接用 TestClient 取接口 JSON，再注入页面。产物 web/snapshot.html
可用浏览器直接打开，也可用 chromium --headless --screenshot 截图。

用法：python -m scripts.make_snapshot
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from api.app import app  # noqa: E402

WEB = ROOT / "web"
client = TestClient(app)

URLS = [
    "/api/summary",
    "/api/devices",
    "/api/devices/SRV-A02/curve?hours=24",
    "/api/alerts?status=pending&limit=40",
    "/api/stats/daily?limit=12",
    "/api/models",
]


def main() -> None:
    snap = {}
    for u in URLS:
        r = client.get(u)
        if r.status_code != 200:
            print(f"[snapshot] 跳过 {u}: HTTP {r.status_code}")
            continue
        snap[u] = r.json()

    # 页面默认会请求健康分最低的设备，这里保证该请求也有数据
    devs = snap.get("/api/devices", [])
    if devs:
        first = devs[0]["device_id"]
        u = f"/api/devices/{first}/curve?hours=24"
        snap[u] = client.get(u).json()

    html = (WEB / "index.html").read_text(encoding="utf-8")
    html = html.replace('<script src="/static/vendor/chart.umd.js"></script>',
                        '<script src="vendor/chart.umd.js"></script>')
    inject = ("<script>window.__SNAPSHOT__ = "
              + json.dumps(snap, ensure_ascii=False)
              + ";</script>")
    html = html.replace("</head>", inject + "\n</head>")
    out = WEB / "snapshot.html"
    out.write_text(html, encoding="utf-8")
    print(f"[snapshot] 生成 {out}（{len(snap)} 个接口快照，{len(html) // 1024} KB）")


if __name__ == "__main__":
    main()
