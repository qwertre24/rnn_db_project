"""训练脚本：只用正常数据训练 LSTM-AE，标定阈值，在时间上更晚的测试段评估。

用法：
    python -m model.train                    # 默认 LSTM，40 epoch
    python -m model.train --rnn gru --tag gru # 对比实验：GRU
    python -m model.train --epochs 60 --hidden 48

产物：
    artifacts/models/<tag>.pt            模型权重
    artifacts/models/<tag>_scaler.pkl    标准化参数
    artifacts/reports/<tag>_metrics.json 全部指标（写报告直接引用）
    artifacts/reports/<tag>_loss.png 等 4 张图
    model_run 表新增一行（记录超参与指标，供系统溯源）
"""
from __future__ import annotations

import argparse
import json
import pickle
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import roc_auc_score
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

# 兼容直接运行该文件（PyCharm 里右键 Run，或在项目外 `python model/train.py`）：
# 把项目根加入 sys.path，`import config` 才找得到；用 python -m 时本行无副作用。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from db import db as dao
from model.model import SeqAutoEncoder
from pipeline import viz
from pipeline.dataset import build_sequences, time_split

import matplotlib.pyplot as plt  # noqa: E402  (viz 已设置 Agg 后端)

MODEL_DIR = config.ARTIFACT_DIR / "models"
REPORT_DIR = config.ARTIFACT_DIR / "reports"
MODEL_DIR.mkdir(parents=True, exist_ok=True)
REPORT_DIR.mkdir(parents=True, exist_ok=True)

CLASS_CN = {
    "normal": "正常", "cpu_spike": "CPU 突升", "mem_leak": "内存泄漏",
    "temp_rise": "散热异常温升", "io_block": "磁盘 IO 阻塞", "net_dropout": "网络断流",
}


def scale_fit(X: np.ndarray) -> SimpleNamespace:
    mean = X.reshape(-1, X.shape[-1]).mean(axis=0)
    std = X.reshape(-1, X.shape[-1]).std(axis=0)
    std[std < 1e-6] = 1.0
    return SimpleNamespace(mean=mean.astype(np.float32), scale=std.astype(np.float32))


def scale_apply(X: np.ndarray, sc: SimpleNamespace) -> np.ndarray:
    return ((X - sc.mean) / sc.scale).astype(np.float32)


@torch.no_grad()
def score_all(model: SeqAutoEncoder, X: np.ndarray, agg: str = "topk",
              topk_ratio: float = 0.25, batch: int = 512) -> np.ndarray:
    model.eval()
    parts = []
    for i in range(0, len(X), batch):
        parts.append(model.anomaly_score(torch.from_numpy(X[i:i + batch]),
                                         agg=agg, topk_ratio=topk_ratio))
    return torch.cat(parts).numpy().astype(np.float64)


def binary_metrics(scores: np.ndarray, y_true: np.ndarray, thr: float) -> dict:
    pred = (scores >= thr).astype(int)
    tp = int(((pred == 1) & (y_true == 1)).sum())
    fp = int(((pred == 1) & (y_true == 0)).sum())
    fn = int(((pred == 0) & (y_true == 1)).sum())
    tn = int(((pred == 0) & (y_true == 0)).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    fpr = fp / (fp + tn) if fp + tn else 0.0
    auc = float(roc_auc_score(y_true, scores)) if len(np.unique(y_true)) > 1 else float("nan")
    return {"threshold": float(thr), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": round(precision, 4), "recall": round(recall, 4),
            "f1": round(f1, 4), "fpr": round(fpr, 4), "auc": round(auc, 4)}


def best_f1_threshold(scores: np.ndarray, y_true: np.ndarray) -> tuple[float, float]:
    """在测试集上扫阈值找最佳 F1（有监督上界，仅用于对比分析）。"""
    cand = np.unique(np.quantile(scores, np.linspace(0.5, 0.999, 250)))
    best_t, best_f1 = float(cand[0]), 0.0
    for t in cand:
        m = binary_metrics(scores, y_true, float(t))
        if m["f1"] > best_f1:
            best_f1, best_t = m["f1"], float(t)
    return best_t, best_f1


def plot_results(tag: str, history: list[dict], scores_test: np.ndarray,
                 y_test: np.ndarray, meta_test: pd.DataFrame, thr: float,
                 metrics: dict, best_t: float) -> list[Path]:
    viz.setup()
    paths = []

    # 1) 训练曲线
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    ep = [h["epoch"] for h in history]
    ax.plot(ep, [h["train_loss"] for h in history], color=viz.C_MAIN, lw=1.8, label="训练重构 MSE")
    ax.set_xlabel("epoch")
    ax.set_ylabel("重构误差 MSE")
    ax.set_title(f"{tag.upper()} 训练过程")
    ax.legend()
    paths.append(viz.save(fig, REPORT_DIR / f"{tag}_loss.png"))

    # 2) 正常 / 故障样本的异常分分布
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    bins = np.logspace(np.log10(max(scores_test.min(), 1e-8)),
                       np.log10(scores_test.max()), 45)
    ax.hist(scores_test[y_test == 0], bins=bins, color=viz.C_OK, alpha=0.65, label="正常样本")
    ax.hist(scores_test[y_test == 1], bins=bins, color=viz.C_FAULT, alpha=0.75, label="故障样本")
    ax.axvline(thr, color=viz.C_GREY, ls="--", lw=1.6, label=f"阈值 {thr:.3f}")
    ax.axvline(best_t, color=viz.C_MAIN, ls=":", lw=1.6, label=f"最佳F1阈值 {best_t:.3f}")
    ax.set_xscale("log")
    ax.set_xlabel("异常分（重构误差，对数轴）")
    ax.set_ylabel("样本数")
    ax.set_title("测试集异常分分布：两类是否可分")
    ax.legend(fontsize=9)
    paths.append(viz.save(fig, REPORT_DIR / f"{tag}_score_hist.png"))

    # 3) 混淆矩阵
    fig, ax = plt.subplots(figsize=(4.4, 3.8))
    cm = np.array([[metrics["tn"], metrics["fp"]], [metrics["fn"], metrics["tp"]]])
    ax.imshow(cm, cmap="Blues")
    for i in range(2):
        for j in range(2):
            ax.text(j, i, cm[i, j], ha="center", va="center", fontsize=14,
                    color="#111" if cm[i, j] < cm.max() * 0.6 else "#fff")
    ax.set_xticks([0, 1], ["判正常", "判异常"])
    ax.set_yticks([0, 1], ["真实正常", "真实故障"])
    ax.set_title(f"混淆矩阵  F1={metrics['f1']:.3f}")
    ax.grid(False)
    paths.append(viz.save(fig, REPORT_DIR / f"{tag}_confusion.png"))

    # 4) 按故障类型的召回率
    recall_by_type = []
    pred = (scores_test >= thr).astype(int)
    for ft in ["cpu_spike", "mem_leak", "temp_rise", "io_block", "net_dropout"]:
        mask = (meta_test["fault_type"] == ft).to_numpy()
        if mask.sum() == 0:
            continue
        recall_by_type.append((CLASS_CN.get(ft, ft), float(pred[mask].mean()), int(mask.sum())))
    fig, ax = plt.subplots(figsize=(7.0, 3.6))
    names = [r[0] for r in recall_by_type]
    vals = [r[1] for r in recall_by_type]
    colors = [viz.C_OK if v >= 0.8 else (viz.C_MAIN if v >= 0.6 else viz.C_FAULT) for v in vals]
    bars = ax.barh(names, vals, color=colors, height=0.55)
    for b, r in zip(bars, recall_by_type):
        ax.text(b.get_width() + 0.01, b.get_y() + b.get_height() / 2,
                f"{r[1]:.0%}  (n={r[2]})", va="center", fontsize=9)
    ax.set_xlim(0, 1.12)
    ax.set_xlabel("召回率")
    ax.set_title("各类故障的检出率：哪类故障最难抓")
    paths.append(viz.save(fig, REPORT_DIR / f"{tag}_recall_by_type.png"))
    return paths


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rnn", default="lstm", choices=["lstm", "gru"])
    ap.add_argument("--tag", default=None)
    ap.add_argument("--epochs", type=int, default=config.EPOCHS)
    ap.add_argument("--hidden", type=int, default=config.HIDDEN_DIM)
    ap.add_argument("--latent", type=int, default=config.LATENT_DIM)
    ap.add_argument("--batch", type=int, default=config.BATCH_SIZE)
    ap.add_argument("--lr", type=float, default=config.LR)
    ap.add_argument("--agg", default="topk", choices=["mean", "topk"])
    ap.add_argument("--topk", type=float, default=0.25)
    ap.add_argument("--patience", type=int, default=8)
    ap.add_argument("--note", default="")
    # 消融开关：故意"不做缓冲期处理"，用来量化这一步对指标的影响。
    # 正常流程不要打开——打开后故障恢复期的残留样本会被当成正常样本训练，
    # 评估时也会被算成误报，F1 会明显下降（报告 4.3 节用这个数当证据）。
    ap.add_argument("--ignore-buffer", action="store_true",
                    help="消融实验：不排除 near_fault 缓冲期样本")
    args = ap.parse_args()
    tag = args.tag or f"{args.rnn}_ae"

    torch.set_num_threads(2)
    torch.manual_seed(config.SEED)
    np.random.seed(config.SEED)

    t0 = time.time()
    X, y, meta = build_sequences()
    train_mask, test_mask = time_split(meta)

    # 训练段内部再切出末尾 10% 作校准集（只用于定阈值，不参与训练）
    cal_cut = meta.loc[train_mask, "window_end"].quantile(0.9)
    # 只用"干净正常"样本训练：当前正常 且 近 2 小时无故障。
    # 否则模型会把故障恢复期的残留形态当成正常学进去，检测能力被削弱。
    # --ignore-buffer 时退回"朴素做法"（所有 y==0 都当正常），用于消融对照。
    if args.ignore_buffer:
        clean = (y == 0)
    else:
        clean = (meta["near_fault"].to_numpy() == 0) & (y == 0)
    fit_mask = train_mask & (meta["window_end"] <= cal_cut).to_numpy() & clean
    cal_mask = train_mask & (meta["window_end"] > cal_cut).to_numpy() & clean
    print(f"[train] 训练样本 {fit_mask.sum()}，校准样本 {cal_mask.sum()}，"
          f"测试样本 {test_mask.sum()}（故障 {y[test_mask].sum()}），"
          f"干净训练样本过滤后 {fit_mask.sum()}"
          f"{'　[消融：未排除缓冲期]' if args.ignore_buffer else ''}")

    sc = scale_fit(X[fit_mask])
    X_train = scale_apply(X[fit_mask], sc)
    X_cal = scale_apply(X[cal_mask], sc)
    X_test = scale_apply(X[test_mask], sc)

    n_feat = X.shape[-1]
    model = SeqAutoEncoder(n_feat, args.hidden, args.latent, config.NUM_LAYERS, args.rnn)
    print(f"[train] 模型参数量 {sum(p.numel() for p in model.parameters()):,}，结构 {args.rnn.upper()}-AE")

    loader = DataLoader(TensorDataset(torch.from_numpy(X_train)),
                        batch_size=args.batch, shuffle=True, drop_last=True)
    opt = torch.optim.Adam(model.parameters(), lr=args.lr)
    loss_fn = nn.MSELoss()

    history, best_loss, best_state, bad = [], float("inf"), None, 0
    for ep in range(1, args.epochs + 1):
        model.train()
        total, n = 0.0, 0
        for (batch,) in loader:
            opt.zero_grad()
            rec = model(batch)
            loss = loss_fn(rec, batch)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            total += loss.item() * len(batch)
            n += len(batch)
        avg = total / max(n, 1)
        history.append({"epoch": ep, "train_loss": round(avg, 6)})
        if ep % 5 == 0 or ep == 1:
            print(f"       epoch {ep:3d}  train_mse {avg:.5f}")
        if avg < best_loss - 1e-5:
            best_loss, bad = avg, 0
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
        else:
            bad += 1
            if bad >= args.patience:
                print(f"[train] 早停于 epoch {ep}（{args.patience} 轮无改善）")
                break
    if best_state:
        model.load_state_dict(best_state)

    # ---- 阈值：正常样本重构误差的分位数
    sc_cal = score_all(model, X_cal, args.agg, args.topk)
    thr = float(np.percentile(sc_cal, config.THRESHOLD_PERCENTILE))
    thr_p90 = float(np.percentile(sc_cal, 90))
    thr_p95 = float(np.percentile(sc_cal, 95))
    print(f"[train] 校准集得分 mean={sc_cal.mean():.4f}  "
          f"p90={thr_p90:.4f}  p{config.THRESHOLD_PERCENTILE:.0f}={thr:.4f}")

    # ---- 测试集评估
    sc_all_test = score_all(model, X_test, args.agg, args.topk)
    y_all_test = y[test_mask]
    # 评估口径：正样本 = 当前时刻故障；负样本只取"近 2 小时无故障"的干净样本，
    # 故障恢复期的正常样本（near_fault=1）不计入误报（这是时序检测的通行做法）。
    # --ignore-buffer 消融时故意不排除，让"不做缓冲期处理"的代价暴露出来。
    if args.ignore_buffer:
        keep = np.ones(len(y_all_test), dtype=bool)
    else:
        keep = (y_all_test == 1) | (meta.loc[test_mask, "near_fault"].to_numpy() == 0)
    sc_test, y_test = sc_all_test[keep], y_all_test[keep]
    meta_test = meta[test_mask].reset_index(drop=True)[keep].reset_index(drop=True)
    n_ignored = int((~keep).sum())
    metrics = binary_metrics(sc_test, y_test, thr)
    metrics["threshold_p90"] = binary_metrics(sc_test, y_test, thr_p90)
    metrics["threshold_p95"] = binary_metrics(sc_test, y_test, thr_p95)
    best_t, best_f1 = best_f1_threshold(sc_test, y_test)
    metrics["oracle_best_f1"] = {"threshold": round(best_t, 4), "f1": round(best_f1, 4)}
    metrics["calibration"] = {"n": int(cal_mask.sum()), "score_mean": round(float(sc_cal.mean()), 4),
                              "p90": round(thr_p90, 4), "p95": round(thr_p95, 4),
                              "p99": round(thr, 4)}
    metrics["train"] = {"n": int(fit_mask.sum()), "epochs_run": len(history),
                        "best_loss": round(best_loss, 6),
                        "params": int(sum(p.numel() for p in model.parameters()))}
    metrics["test"] = {"n": int(keep.sum()), "faults": int(y_test.sum()),
                       "fault_ratio": round(float(y_test.mean()), 4),
                       "ignored_buffer_samples": n_ignored}
    # 用 {**a, **b} 而不是 a | b：dict 合并运算符要求 Python 3.9+，这里兼容 3.8
    metrics["config"] = {**vars(args), "seq_len": config.SEQ_LEN, "n_feat": n_feat}

    recall_by_type = {}
    pred = (sc_test >= thr).astype(int)
    for ft in CLASS_CN:
        mask = (meta_test["fault_type"] == ft).to_numpy()
        if mask.sum():
            recall_by_type[ft] = {"n": int(mask.sum()), "recall": round(float(pred[mask].mean()), 4)}
    metrics["recall_by_type"] = recall_by_type

    print(f"[eval] 聚合={args.agg} 阈值 {thr:.4f} → precision {metrics['precision']:.3f}  "
          f"recall {metrics['recall']:.3f}  F1 {metrics['f1']:.3f}  AUC {metrics['auc']:.3f}")
    print(f"[eval] 最佳F1阈值 {best_t:.4f} → F1 {best_f1:.3f}（有监督上界，仅作对比）")

    # ---- 落盘
    model_path = MODEL_DIR / f"{tag}.pt"
    scaler_path = MODEL_DIR / f"{tag}_scaler.pkl"
    torch.save({"state_dict": model.state_dict(),
                "config": {"n_feat": n_feat, "hidden_dim": args.hidden,
                           "latent_dim": args.latent, "num_layers": config.NUM_LAYERS,
                           "rnn_type": args.rnn, "agg": args.agg,
                           "topk_ratio": args.topk}},
               model_path)
    scaler_path.write_bytes(pickle.dumps(sc))

    plots = plot_results(tag, history, sc_test, y_test, meta_test, thr, metrics, best_t)
    metrics["plots"] = [str(p.relative_to(config.BASE_DIR)) for p in plots]

    metrics_path = REPORT_DIR / f"{tag}_metrics.json"
    metrics_path.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- 训练批次入库（模型元数据溯源）
    run_id = dao.execute(
        "INSERT INTO model_run (model_name, model_type, seq_len, hidden_dim, epochs, batch_size, "
        "learning_rate, train_loss, threshold, val_f1, val_auc, model_path, scaler_path, note) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)" if config.DB_TYPE == "sqlite" else
        "INSERT INTO model_run (model_name, model_type, seq_len, hidden_dim, epochs, batch_size, "
        "learning_rate, train_loss, threshold, val_f1, val_auc, model_path, scaler_path, note) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (tag, f"{args.rnn.upper()}-AE", config.SEQ_LEN, args.hidden, len(history), args.batch,
         args.lr, best_loss, thr, metrics["f1"], metrics["auc"], str(model_path), str(scaler_path),
         args.note or "正常数据无监督训练"),
    )
    print(f"[train] model_run 记录 run_id={run_id}，耗时 {time.time() - t0:.1f}s")
    print(f"[train] 指标 {metrics_path}")


if __name__ == "__main__":
    main()
