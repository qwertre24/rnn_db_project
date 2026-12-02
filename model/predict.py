"""推理落库：对最近若干天打分，把结果写进 anomaly 表，由触发器自动生成告警。

用法：
    python -m model.predict                 # 用最新训练批次，检测最近 7 天
    python -m model.predict --days 30       # 检测最近 30 天
    python -m model.predict --run_id 2      # 指定训练批次

落库后的数据流：
    anomaly(判为异常) --触发器 trg_anomaly_to_alert--> alert(pending) --> 运维处理 --> maintenance_record
"""
from __future__ import annotations

import argparse
import json
import pickle
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from db import db as dao
from model.model import SeqAutoEncoder
from model.train import binary_metrics, scale_apply
from pipeline.dataset import build_sequences

DAO_PH = "%s" if config.DB_TYPE == "mysql" else "?"

SEVERITY_CN = {"critical": "紧急", "major": "重要", "minor": "一般"}


def load_run(run_id: int | None) -> dict:
    if run_id is None:
        # 默认选验证 F1 最高的批次（不是最新批次）：模型好用才是硬标准
        run = dao.query_one(
            "SELECT * FROM model_run WHERE val_f1 IS NOT NULL "
            "ORDER BY val_f1 DESC, run_id DESC LIMIT 1")
    else:
        run = dao.query_one(f"SELECT * FROM model_run WHERE run_id = {DAO_PH}", (run_id,))
    if not run:
        raise SystemExit("model_run 无记录，请先运行 python -m model.train")
    return run


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run_id", type=int, default=None)
    ap.add_argument("--days", type=float, default=7.0, help="检测最近多少天（相对数据最后时刻）")
    args = ap.parse_args()

    torch.set_num_threads(2)
    t0 = time.time()
    run = load_run(args.run_id)
    ckpt = torch.load(run["model_path"], map_location="cpu", weights_only=False)
    # config 里混有推理参数（agg/topk_ratio），构造网络时只取结构相关的键
    net_cfg = {k: v for k, v in ckpt["config"].items()
               if k in ("n_feat", "hidden_dim", "latent_dim", "num_layers", "rnn_type")}
    model = SeqAutoEncoder(**net_cfg)
    model.load_state_dict(ckpt["state_dict"])
    sc = pickle.loads(Path(run["scaler_path"]).read_bytes())
    agg = ckpt["config"].get("agg", "mean")
    ratio = ckpt["config"].get("topk_ratio", 0.25)
    thr = float(run["threshold"])
    print(f"[predict] 使用 run_id={run['run_id']} 模型 {run['model_name']}，阈值 {thr:.4f}，"
          f"聚合方式 {agg}")

    # 时间下界锚定"数据最后时刻"而不是墙上时钟：否则同一份数据在不同时刻重跑，
    # 推理窗口会随时间往前滑，行数与指标都会变，报告数字就无法复现。
    latest = dao.query_one("SELECT MAX(window_end) AS t FROM feature_window")
    anchor = pd.Timestamp(latest["t"]) if latest and latest["t"] else pd.Timestamp.now()
    since = (anchor - pd.Timedelta(days=args.days)).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[predict] 数据截至 {anchor}，检测 {since} 之后的窗口")
    X, y, meta = build_sequences(since=since)
    if len(X) == 0:
        raise SystemExit("该时间段无可用样本")

    scores = model.anomaly_score(torch.from_numpy(scale_apply(X, sc)), agg=agg, topk_ratio=ratio)
    scores = scores.numpy().astype(np.float64)
    pred = (scores >= thr).astype(int)

    # 线上只保留"当前生效模型"的结果：清掉其他批次与本次重复的旧记录，
    # 否则同一窗口会有多条结果、告警重复堆积（alert 随 anomaly 级联删除）。
    dao.execute(f"DELETE FROM anomaly WHERE run_id <> {DAO_PH}", (run["run_id"],))
    dao.execute(f"DELETE FROM anomaly WHERE run_id = {DAO_PH}", (run["run_id"],))

    ph = DAO_PH
    rows = [
        (int(w), str(d), str(t), float(s), thr, int(p), str(ft), int(nf), int(run["run_id"]))
        for w, d, t, s, p, ft, nf in zip(
            meta["window_id"], meta["device_id"], meta["window_end"],
            np.round(scores, 6), pred, meta["fault_type"], meta["near_fault"])
    ]
    dao.executemany(
        f"INSERT INTO anomaly (window_id, device_id, window_start, score, threshold, "
        f"is_anomaly, true_label, near_fault, run_id) VALUES "
        f"({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})",
        rows,
    )
    print(f"[predict] anomaly 写入 {len(rows)} 行，判为异常 {int(pred.sum())} 个窗口")

    # ---- 告警统计（alert 由触发器生成）
    alerts = dao.query(
        "SELECT severity, COUNT(*) AS n FROM alert GROUP BY severity"
    )
    pending = dao.query_one("SELECT COUNT(*) AS n FROM alert WHERE status='pending'")
    pending_dev = dao.query(
        "SELECT device_id, COUNT(*) AS n FROM alert WHERE status='pending' "
        "GROUP BY device_id ORDER BY n DESC"
    )
    sev_text = "  ".join(
        "{}({}):{}".format(SEVERITY_CN.get(a["severity"], a["severity"]), a["severity"], a["n"])
        for a in alerts
    )
    print(f"[predict] 累计告警 {sum(a['n'] for a in alerts)} 条（{sev_text}），"
          f"待处理 {pending['n']} 条")
    for d in pending_dev:
        print(f"       待处理告警 {d['device_id']}: {d['n']} 条")

    # ---- 该批次的检测效果（与训练时的口径一致：缓冲期正常样本不计误报）
    keep = (y == 1) | (meta["near_fault"].to_numpy() == 0)
    m = binary_metrics(scores[keep], y[keep], thr)
    print(f"[predict] 本次落库批次评估：P {m['precision']:.3f}  R {m['recall']:.3f}  "
          f"F1 {m['f1']:.3f}  FPR {m['fpr']:.3f}")

    summary = {
        "run_id": int(run["run_id"]), "model": run["model_name"], "days": args.days,
        "threshold": thr, "agg": agg, "windows": len(rows),
        "flagged": int(pred.sum()), "alerts_total": sum(a["n"] for a in alerts),
        "alerts_pending": pending["n"], "metrics": m,
        "generated_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    out = config.ARTIFACT_DIR / "reports" / "predict_summary.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[predict] 汇总 {out}，耗时 {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
