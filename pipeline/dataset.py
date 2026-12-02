"""序列数据集构建：把 feature_window 变成 (样本, 时间步, 特征) 的三维张量。

一个样本 = 连续 SEQ_LEN 个特征窗口（36 × 10min ≈ 6 小时上下文），
标签 = 最后一个窗口对应时刻是否故障。训练与推理共用这段逻辑，保证线上/离线一致。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from db import db as dao


def load_feature_frame() -> pd.DataFrame:
    rows = dao.query(
        "SELECT window_id, device_id, window_start, window_end, "
        + ", ".join(config.FEATURE_COLS) +
        ", is_fault, near_fault, fault_type FROM feature_window ORDER BY device_id, window_end"
    )
    df = pd.DataFrame(rows)
    if df.empty:
        raise SystemExit("feature_window 为空，请先运行 python -m pipeline.etl")
    df["window_end"] = pd.to_datetime(df["window_end"])
    return df


def build_sequences(seq_len: int = config.SEQ_LEN, since=None,
                   ) -> tuple[np.ndarray, np.ndarray, pd.DataFrame]:
    """返回 X(N, L, F)、y(N,)、meta(N 行：device_id/window_id/window_end/is_fault/near_fault/fault_type)。

    since：可选时间下界（如只对最近 7 天推理）。序列在完整历史上切好再筛选，
    保证每个样本仍有完整的 seq_len 上下文，不会被截断。
    """
    df = load_feature_frame()
    step = pd.Timedelta(minutes=config.PERIOD_MIN)

    xs, ys, metas = [], [], []
    for dev, g in df.groupby("device_id", sort=True):
        g = g.sort_values("window_end").reset_index(drop=True)
        vals = g[config.FEATURE_COLS].to_numpy(dtype=np.float32)
        # 时间连续才切序列，缺口处断开（模拟真实采集中断，避免拼接假样本）
        contiguous = np.ones(len(g), dtype=bool)
        if len(g) > 1:
            contiguous[1:] = (g["window_end"].diff().iloc[1:] == step).to_numpy()
        for i in range(seq_len - 1, len(g)):
            if not contiguous[i - seq_len + 1:i + 1].all():
                continue
            xs.append(vals[i - seq_len + 1:i + 1])
            ys.append(int(g.at[i, "is_fault"]))
            metas.append({
                "device_id": dev,
                "window_id": int(g.at[i, "window_id"]),
                "window_end": g.at[i, "window_end"],
                "is_fault": int(g.at[i, "is_fault"]),
                "near_fault": int(g.at[i, "near_fault"]),
                "fault_type": g.at[i, "fault_type"],
            })
    X = np.stack(xs).astype(np.float32)
    y = np.array(ys, dtype=np.int64)
    meta = pd.DataFrame(metas)
    if since is not None:
        keep = (meta["window_end"] >= pd.Timestamp(since)).to_numpy()
        X, y, meta = X[keep], y[keep], meta[keep].reset_index(drop=True)
    return X, y, meta


def time_split(meta: pd.DataFrame, ratio: float = config.TRAIN_RATIO) -> tuple[np.ndarray, np.ndarray]:
    """按时间先后切分（不是随机切分）：前 ratio 训练，后段测试，防止未来信息泄漏。"""
    cut = meta["window_end"].quantile(ratio)
    train_mask = (meta["window_end"] <= cut).to_numpy()
    test_mask = ~train_mask
    return train_mask, test_mask


def main() -> None:
    X, y, meta = build_sequences()
    train_mask, test_mask = time_split(meta)
    print(f"[dataset] 样本 {X.shape} 故障占比 {y.mean():.2%}")
    print(f"[dataset] 训练段 {train_mask.sum()} 条（其中正常 {(y[train_mask]==0).sum()}），"
          f"测试段 {test_mask.sum()} 条（其中故障 {y[test_mask].sum()}）")
    cut = meta.loc[test_mask, "window_end"].min()
    print(f"[dataset] 切分时刻 {cut}")


if __name__ == "__main__":
    main()
