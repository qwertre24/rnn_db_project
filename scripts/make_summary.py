"""把数据库与指标 JSON 里的实测数字汇总成一份 Markdown，作为报告的唯一数据源。

为什么需要它：README、数据字典、报告正文里的数字如果各写各的，
重跑一次就会互相对不上（本项目最初就踩过：README 写 F1 0.761，
artifacts 里的 JSON 是 0.777，库里又是另一个模型）。
现在统一从库里现算，报告只引用本文件。

产物：artifacts/reports/results_summary.md

用法：python -m scripts.make_summary
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from db import db as dao  # noqa: E402

REPORT_DIR = config.ARTIFACT_DIR / "reports"
OUT = REPORT_DIR / "results_summary.md"

CN = {
    "normal": "正常", "cpu_spike": "CPU 突升", "mem_leak": "内存泄漏",
    "temp_rise": "散热异常温升", "io_block": "磁盘 IO 阻塞", "net_dropout": "网络断流",
}
ORDER = ["lstm_mean", "lstm_topk", "gru_topk", "lstm_mean_nobuf"]


def load_metrics() -> list[dict]:
    items = []
    for p in REPORT_DIR.glob("*_metrics.json"):
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        m["_tag"] = p.name.replace("_metrics.json", "")
        items.append(m)
    items.sort(key=lambda m: (ORDER.index(m["_tag"]) if m["_tag"] in ORDER else 99,
                              m["_tag"]))
    return items


def main() -> None:
    one = lambda sql: dao.query_one(sql)["n"]  # noqa: E731
    n_dev = one("SELECT COUNT(*) n FROM device")
    n_reading = one("SELECT COUNT(*) n FROM sensor_reading")
    n_log = one("SELECT COUNT(*) n FROM log_event")
    n_win = one("SELECT COUNT(*) n FROM feature_window")
    n_anom = one("SELECT COUNT(*) n FROM anomaly")
    n_flag = one("SELECT COUNT(*) n FROM anomaly WHERE is_anomaly=1")
    n_alert = one("SELECT COUNT(*) n FROM alert")
    n_maint = one("SELECT COUNT(*) n FROM maintenance_record")

    span = dao.query_one("SELECT MIN(ts) a, MAX(ts) b FROM sensor_reading")
    fault = dao.query("SELECT fault_type, COUNT(*) n FROM sensor_reading "
                      "WHERE fault_type <> 'normal' GROUP BY fault_type ORDER BY n DESC")
    fault_pts = sum(r["n"] for r in fault)

    status = {r["status"]: r["n"] for r in
              dao.query("SELECT status, COUNT(*) n FROM alert GROUP BY status")}
    sev = {r["severity"]: r["n"] for r in
           dao.query("SELECT severity, COUNT(*) n FROM alert GROUP BY severity")}
    maint = {r["result"]: r["n"] for r in
             dao.query("SELECT result, COUNT(*) n FROM maintenance_record GROUP BY result")}

    runs = dao.query("SELECT * FROM model_run ORDER BY run_id")
    metrics = load_metrics()
    # 线上生效模型 = 校验 F1 最高批次（与 model/predict.py 的选择规则一致）
    active = dao.query_one(
        "SELECT model_name FROM model_run WHERE val_f1 IS NOT NULL "
        "ORDER BY val_f1 DESC, run_id DESC LIMIT 1")
    main_tag = active["model_name"] if active else (metrics[0]["_tag"] if metrics else None)
    main_m = next((m for m in metrics if m["_tag"] == main_tag), metrics[0] if metrics else None)

    L = [
        "# 实测结果汇总（报告唯一数据源）",
        "",
        f"> 生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}　|　"
        f"数据库：`{config.SQLITE_PATH.name}`　|　"
        f"脚本：`python -m scripts.make_summary`",
        "",
        "> 本文件所有数字都从当前数据库现算，**报告正文只引用这里的值**。",
        "> 重跑全流程后请重新执行本脚本，不要手工改数。",
        "",
        "## 一、数据规模",
        "",
        "| 项目 | 数值 |",
        "|---|---:|",
        f"| 设备数 | {n_dev} |",
        f"| 时间跨度 | {span['a']} → {span['b']} |",
        f"| 采样间隔 | {config.PERIOD_MIN} 分钟 |",
        f"| 读数总量 | {n_reading} |",
        f"| 日志条数 | {n_log} |",
        f"| 特征窗口 | {n_win} |",
        f"| 故障点 | {fault_pts}（{fault_pts / n_reading:.2%}） |",
        "",
        "| 故障类型 | 故障点数 | 占比 |",
        "|---|---:|---:|",
    ]
    for r in fault:
        L.append(f"| {CN.get(r['fault_type'], r['fault_type'])} | {r['n']} | {r['n'] / n_reading:.2%} |")

    L += [
        "",
        "## 二、模型对比实验（测试段，阈值取自校准集 99 分位）",
        "",
        "| 模型 | 编码器 | 聚合方式 | 参数量 | 精确率 | 召回率 | F1 | AUC | 阈值 | 备注 |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for m in metrics:
        cfg = m.get("config", {})
        if "nobuf" in m["_tag"]:
            note = "消融：不排除缓冲期样本"
        elif m["_tag"] == main_tag:
            note = "**线上生效**（校验 F1 最高）"
        else:
            note = "对比实验"
        L.append(
            f"| {m['_tag']} | {cfg.get('rnn', '-').upper()} | {cfg.get('agg', '-')} | "
            f"{m.get('train', {}).get('params', '-')} | {m['precision']:.3f} | "
            f"{m['recall']:.3f} | **{m['f1']:.3f}** | {m['auc']:.3f} | "
            f"{m['threshold']:.3f} | {note} |"
        )

    L += [
        "",
        "## 三、阈值分位数对比（同一模型，只换阈值）",
        "",
        "| 阈值来源 | 阈值 | 精确率 | 召回率 | F1 | 误报率 FPR |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for m in ([main_m] if main_m else []):
        for name, key in [("校准集 p90", "threshold_p90"), ("校准集 p95", "threshold_p95")]:
            d = m[key]
            L.append(f"| {name} | {d['threshold']:.3f} | {d['precision']:.3f} | "
                     f"{d['recall']:.3f} | {d['f1']:.3f} | {d['fpr']:.4f} |")
        L.append(f"| 校准集 p99（采用） | {m['threshold']:.3f} | {m['precision']:.3f} | "
                 f"{m['recall']:.3f} | {m['f1']:.3f} | {m['fpr']:.4f} |")
        o = m["oracle_best_f1"]
        L.append(f"| 测试集最优（仅对照，禁用） | {o['threshold']:.3f} | — | — | "
                 f"{o['f1']:.3f} | — |")

    L += [
        "",
        "## 四、按故障类型的召回（与主模型同批次）",
        "",
        "| 故障类型 | 测试样本数 | 召回率 |",
        "|---|---:|---:|",
    ]
    for m in ([main_m] if main_m else []):
        for k, v in m.get("recall_by_type", {}).items():
            L.append(f"| {CN.get(k, k)} | {v['n']} | {v['recall']:.3f} |")

    L += [
        "",
        "## 五、推理与告警链路",
        "",
        "| 项目 | 数值 |",
        "|---|---:|",
        f"| 推理窗口（最近 7 天） | {n_anom} |",
        f"| 判为异常 | {n_flag}（{n_flag / n_anom:.2%}） |",
        f"| 告警总数（触发器生成，已抑制） | {n_alert} |",
        f"| 　紧急 critical | {sev.get('critical', 0)} |",
        f"| 　重要 major | {sev.get('major', 0)} |",
        f"| 　一般 minor | {sev.get('minor', 0)} |",
        f"| 告警状态：closed / ack / pending | "
        f"{status.get('closed', 0)} / {status.get('ack', 0)} / {status.get('pending', 0)} |",
        f"| 处置记录 | {n_maint} |",
        f"| 　其中误报 false_positive | {maint.get('false_positive', 0)} |",
        f"| 　其中已解决 resolved | {maint.get('resolved', 0)} |",
        "",
        "## 六、训练批次（数据血缘：每个结论都能反查到 run_id）",
        "",
        "| run_id | 模型名 | 类型 | epochs | 阈值 | 校验 F1 | 校验 AUC | 训练时间 |",
        "|---:|---|---|---:|---:|---:|---:|---|",
    ]
    for r in runs:
        L.append(
            f"| {r['run_id']} | {r['model_name']} | {r['model_type']} | {r['epochs']} | "
            f"{r['threshold']:.3f} | {r['val_f1']:.4f} | {r['val_auc']:.4f} | {r['trained_at']} |"
        )

    L += [
        "",
        "## 七、复现说明与口径",
        "",
        f"- 随机种子 `{config.SEED}`；数据时间轴以**运行当天**为终点，向前取 "
        f"{config.DAYS} 天。因此换一天重跑，周末分布随之平移，指标会有小幅波动，",
        "  但数据规模（读数/日志/特征行数）不变。README 里的旧数字来自 2026-11-17 那次运行，"
        "  不可与本次直接比较。",
        "- 评估口径：正样本 = 当前窗口处于故障；负样本只取 `near_fault=0` 的干净正常窗口，",
        "  故障恢复期（`near_fault=1`）的正常窗口不计入误报。",
        "- 阈值：训练段末尾 10% 的干净正常样本（校准集）异常分的 99 分位，",
        "  测试段完全不参与定阈值；“测试集最优阈值”仅作对照，不用于生产。",
        "",
    ]
    OUT.write_text("\n".join(L), encoding="utf-8")
    print(f"[summary] 已写入 {OUT}")


if __name__ == "__main__":
    main()
