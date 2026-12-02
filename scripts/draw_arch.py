"""绘制系统架构与数据流示意图（教学用，可直接插入任务书）。

产物：artifacts/reports/architecture.png
用法：python -m scripts.draw_arch
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline import viz  # noqa: E402

viz.setup(10)

C_BOX = "#F0F5FA"
C_EDGE = "#4A90D9"
C_DB = "#FFF7E6"
C_DB_EDGE = "#D9A441"
C_TEXT = "#1f2937"


def box(ax, x, y, w, h, text, fc=C_BOX, ec=C_EDGE, fs=9.5, bold_first=False):
    p = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12",
                       linewidth=1.0, edgecolor=ec, facecolor=fc)
    ax.add_patch(p)
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs,
            color=C_TEXT, linespacing=1.5,
            fontweight="bold" if bold_first else "normal")


def arrow(ax, p1, p2, style="-|>", ls="-", color="#4A90D9", lw=1.4, rad=0.0):
    a = FancyArrowPatch(p1, p2, arrowstyle=style, mutation_scale=11,
                        linestyle=ls, color=color, linewidth=lw,
                        connectionstyle=f"arc3,rad={rad}")
    ax.add_patch(a)


def main() -> None:
    fig, ax = plt.subplots(figsize=(10.4, 5.6))
    ax.set_xlim(0, 10.4)
    ax.set_ylim(0, 5.6)
    ax.axis("off")

    # ---- 第一层：处理流程
    steps = [
        (0.25, 4.45, 1.65, 0.95, "① 数据采集\n模拟生成 / 现场采集", C_BOX),
        (2.20, 4.45, 1.60, 0.95, "② ETL 特征工程\n滑窗统计 14 维特征", C_BOX),
        (4.05, 4.45, 1.95, 0.95, "③ 序列建模训练\nLSTM-AE（仅正常样本）", C_BOX),
        (6.25, 4.45, 1.55, 0.95, "④ 推理打分\n重构误差 → 异常判定", C_BOX),
        (8.05, 4.45, 2.05, 0.95, "⑤ 告警与处置\n接单 → 处理 → 闭环", C_BOX),
    ]
    for x, y, w, h, t, c in steps:
        box(ax, x, y, w, h, t, fc=c)

    for i in range(len(steps) - 1):
        x1 = steps[i][0] + steps[i][2]
        x2 = steps[i + 1][0]
        arrow(ax, (x1 + 0.02, 4.92), (x2 - 0.02, 4.92))

    # ---- 第二层：数据库
    db_y, db_h = 2.50, 1.44
    box(ax, 0.25, db_y, 9.9, db_h, "", fc=C_DB, ec=C_DB_EDGE)
    ax.text(0.45, db_y + db_h - 0.22, "MySQL 8.0 / SQLite 数据库（8 张表 · 3 个视图 · 3 个触发器）",
            fontsize=10, fontweight="bold", color="#8a5a00", va="center")
    ax.text(5.2, db_y + 0.80,
            "device   |   sensor_reading   |   log_event   |   feature_window\n"
            "model_run   |   anomaly   |   alert   |   maintenance_record",
            ha="center", va="center", fontsize=9, color=C_TEXT, linespacing=1.9)
    ax.text(0.45, db_y + 0.24,
            "复合索引 (device_id, ts) · 外键约束 · 触发器自动生成 alert（60 分钟抑制）· 视图统一统计口径",
            fontsize=8, color="#7a5b18", va="center")

    # 流程与库之间的读写箭头
    read_write = [(0.25, 1.65, "写入"),
                  (2.20, 1.60, "读出"),
                  (4.05, 1.95, "存模型"),
                  (6.25, 1.55, "写结果"),
                  (8.05, 2.05, "写处置")]
    for x, w, label in read_write:
        cx = x + w / 2
        arrow(ax, (cx, 4.43), (cx, db_y + db_h + 0.02), style="<|-|>", lw=1.2)
        ax.text(cx, 4.16, label, ha="center", va="center", fontsize=8, color="#5b6b7c",
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.9))

    # ---- 第三层：应用
    box(ax, 2.4, 0.95, 5.3, 0.85,
        "FastAPI 接口层 + 运维看板（设备健康 / 指标曲线 / 告警处置）",
        fc="#EEF9F1", ec="#48A868", fs=9)
    ax.text(5.05, 0.62, "浏览器访问 http://localhost:8000　·　接口文档 /docs",
            fontsize=8.5, color="#3b7a52", ha="center", va="center")

    arrow(ax, (5.05, 2.48), (5.05, 1.82), style="<|-|>", lw=1.2)
    ax.text(5.25, 2.15, "查询 / 操作", fontsize=8, color="#5b6b7c")

    # ---- 底部说明
    ax.text(0.25, 0.35,
            "说明：①~⑤ 为处理流程，中间黄色为数据库层，底部为应用层。每个环节的数据都落库，"
            "系统可随时从库中复现任一时刻的检测结论。",
            fontsize=8.5, color="#5b6b7c", va="center")

    out = ROOT / "artifacts" / "reports" / "architecture.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"[arch] 生成 {out}")


if __name__ == "__main__":
    main()
