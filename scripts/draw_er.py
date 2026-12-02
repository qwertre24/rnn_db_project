"""绘制 ER 图（8 张表 + 主要联系），供报告第 3 章使用。

仓库原先只有架构图（draw_arch.py），没有 ER 图；报告 D1「ER 建模与三范式」
必须有实体-联系图，所以这里用 matplotlib 直接画，避免依赖 graphviz / draw.io。

产物：artifacts/reports/er_diagram.png
用法：python -m scripts.draw_er
"""
from __future__ import annotations

import sys
from pathlib import Path

from matplotlib import pyplot as plt  # noqa: E402  (viz 已设置 Agg 后端)
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline import viz  # noqa: E402

viz.setup(10)

C_TITLE = "#2b5cff"
C_BODY = "#FFFFFF"
C_FK = "#e5484d"
C_LINE = "#5b6573"
C_TEXT = "#1f2937"

# (名称, 字段列表, x, y, 宽, 高)
ENTITIES = [
    ("device 设备台账",
     ["device_id  PK", "device_name", "device_type", "location", "status"],
     0.15, 3.30, 2.45, 2.55),
    ("sensor_reading 原始读数",
     ["reading_id  PK", "device_id  FK", "ts", "cpu/mem/temp/disk/net", "fault_type*"],
     3.45, 5.65, 3.05, 2.15),
    ("log_event 日志事件",
     ["log_id  PK", "device_id  FK", "ts / level / module", "message", "fault_type*"],
     3.45, 3.30, 3.05, 1.95),
    ("feature_window 滑窗特征",
     ["window_id  PK", "device_id  FK", "window_start / window_end", "14 维统计特征",
      "is_fault* / near_fault"],
     3.45, 0.35, 3.05, 2.15),
    ("model_run 训练批次",
     ["run_id  PK", "model_name / 超参", "threshold", "val_f1 / val_auc", "model_path"],
     7.30, 5.65, 2.55, 2.15),
    ("anomaly 检测结果",
     ["anomaly_id  PK", "window_id  FK", "run_id  FK", "score / threshold", "is_anomaly"],
     7.30, 2.55, 2.55, 2.30),
    ("alert 告警",
     ["alert_id  PK", "anomaly_id  FK·UQ", "device_id  FK", "severity / status", "ack_by / closed_at"],
     10.55, 3.85, 2.55, 2.20),
    ("maintenance_record 处置记录",
     ["record_id  PK", "alert_id  FK·SET NULL", "device_id  FK", "engineer / action",
      "result / cost_minutes"],
     10.55, 0.35, 2.55, 2.45),
]


def entity(ax, name, fields, x, y, w, h):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.10",
                                linewidth=1.1, edgecolor="#c7d2e0", facecolor=C_BODY, zorder=2))
    ax.add_patch(FancyBboxPatch((x, y + h - 0.34), w, 0.34,
                                boxstyle="round,pad=0.02,rounding_size=0.10",
                                linewidth=0, facecolor=C_TITLE, zorder=3))
    ax.text(x + w / 2, y + h - 0.17, name, ha="center", va="center",
            fontsize=8.6, color="white", fontweight="bold", zorder=4)
    for i, f in enumerate(fields):
        color = C_FK if ("FK" in f or "PK" in f) else C_TEXT
        ax.text(x + 0.10, y + h - 0.52 - i * 0.31, f, ha="left", va="center",
                fontsize=8.0, color=color, zorder=4)
    return (x, y, w, h)


def link(ax, p1, p2, label1="1", label2="N", rad=0.0, ls="-", color=C_LINE, lw=1.3,
         t1=0.30, t2=0.72):
    """连线 + 基数标注；标签按连线法向偏移，避免压在线上。"""
    ax.add_patch(FancyArrowPatch(p1, p2, arrowstyle="-", linestyle=ls, color=color,
                                 linewidth=lw, connectionstyle=f"arc3,rad={rad}", zorder=1))
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    dist = max((dx * dx + dy * dy) ** 0.5, 1e-6)
    nx, ny = -dy / dist * 0.14, dx / dist * 0.14
    ux, uy = dx / dist, dy / dist
    for base, sign, lab in ((p1, 1, label1), (p2, -1, label2)):
        ax.text(base[0] + ux * 0.26 * sign + nx,
                base[1] + uy * 0.26 * sign + ny, lab,
                fontsize=8.2, color=color, zorder=5, ha="center", va="center",
                bbox=dict(boxstyle="round,pad=0.12", fc="white", ec="none", alpha=0.85))


def main() -> None:
    fig, ax = plt.subplots(figsize=(13.4, 8.2))
    ax.set_xlim(0, 13.4)
    ax.set_ylim(0, 8.2)
    ax.axis("off")

    box = {}
    for e in ENTITIES:
        box[e[0].split()[0]] = entity(ax, e[0], e[1], *e[2:])

    dev = box["device"]
    rd, lg, fw = box["sensor_reading"], box["log_event"], box["feature_window"]
    mr, an = box["model_run"], box["anomaly"]
    al, mt = box["alert"], box["maintenance_record"]

    # device 1—N 三类原始数据
    link(ax, (dev[0] + dev[2], 5.10), (rd[0], 6.60), "1", "N")
    link(ax, (dev[0] + dev[2], 4.45), (lg[0], 4.30), "1", "N")
    link(ax, (dev[0] + dev[2], 3.75), (fw[0], 1.15), "1", "N")

    # feature_window 1—N anomaly；model_run 1—N anomaly
    link(ax, (fw[0] + fw[2], 1.75), (an[0], 3.20), "1", "N")
    link(ax, (mr[0] + 0.55, mr[1]), (an[0] + 0.55, an[1] + an[3]), "1", "N")

    # anomaly 1—1 alert
    link(ax, (an[0] + an[2], 4.05), (al[0], 4.95), "1", "1", t1=0.35, t2=0.60)

    # alert 1—N maintenance_record（SET NULL）
    link(ax, (al[0] + al[2] * 0.55, al[1] + 0.10), (mt[0] + mt[2] * 0.55, mt[1] + mt[3]),
         "1", "N", t1=0.12, t2=0.88)

    ax.text(0.15, 0.02,
            "说明：* 为真值标签字段，仅用于评估，不进入模型特征；"
            "maintenance_record.alert_id 为 ON DELETE SET NULL（告警清理后处置历史保留），"
            "其余子表对父表为 ON DELETE CASCADE。\n"
            "alert.device_id 与 maintenance_record.device_id 是冗余外键（本可经 anomaly → device 派生），"
            "为「按设备查告警」这条高频查询保留，属有意反范式，图中不重复连线。",
            fontsize=7.6, color="#6b7280", ha="left", va="bottom")

    fig.suptitle("机房设备日志异常检测系统　ER 图（8 表）", fontsize=13, y=0.965)
    out = ROOT / "artifacts" / "reports" / "er_diagram.png"
    viz.save(fig, out)
    print(f"[er] 已生成 {out}")


if __name__ == "__main__":
    main()
