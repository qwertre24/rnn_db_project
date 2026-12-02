"""ETL：从 sensor_reading / log_event 提炼"截至当前时刻"的滑窗特征，写入 feature_window。

设计要点（报告里必须讲清楚）：
1. 每个特征窗口以当前采样点 t 为终点，向前看 WIN 个点（2 小时），
   因此特征只使用历史数据，不存在用未来信息预测当前的泄漏问题；
2. 特征 = 统计量（均值/标准差/最大值/斜率）+ 日志频次 + 网络掉零比例，
   刻意包含"趋势类"特征（slope），这是单点阈值报警抓不到内存泄漏、缓慢温升的原因；
3. 标签（fault_type / is_fault）取当前采样点的真值，仅用于评估，不进入特征。

用法：python -m pipeline.etl
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from db import db as dao

WIN = 12            # 特征窗口点数（12 × 10min = 2 小时）


def _rolling_slope(series: pd.Series, win: int) -> pd.Series:
    """固定窗口最小二乘斜率（向量化实现，比 rolling().apply 快两个数量级）。

    slope = Σ(i - ī)(x_i - x̄) / Σ(i - ī)² ；分母对固定窗口是常数。
    """
    arr = series.to_numpy(dtype=float)
    idx = np.arange(win, dtype=float)
    idx_c = idx - idx.mean()
    denom = float((idx_c ** 2).sum())
    conv = np.convolve(arr, idx_c[::-1], mode="valid") / denom
    out = pd.Series(np.nan, index=series.index, dtype=float)
    out.iloc[win - 1:] = conv
    return out


def build_features() -> pd.DataFrame:
    readings = dao.query(
        "SELECT device_id, ts, cpu_pct, mem_pct, temp_c, disk_io_mb, net_kbps, fault_type "
        "FROM sensor_reading ORDER BY device_id, ts"
    )
    raw = pd.DataFrame(readings)
    if raw.empty:
        raise SystemExit("sensor_reading 为空，请先运行 python -m data_gen.generate_logs")
    raw["ts"] = pd.to_datetime(raw["ts"])

    logs = pd.DataFrame(dao.query(
        "SELECT device_id, ts, level FROM log_event"
    ))
    logs["ts"] = pd.to_datetime(logs["ts"])
    log_cnt = (logs.assign(err=(logs["level"] == "ERROR").astype(int),
                           warn=(logs["level"] == "WARN").astype(int))
                   .groupby(["device_id", "ts"])[["err", "warn"]].sum()
                   .reset_index())

    frames = []
    for dev, g in raw.groupby("device_id", sort=True):
        g = g.sort_values("ts").reset_index(drop=True)
        r = g.rolling(WIN, min_periods=WIN)
        feat = pd.DataFrame({
            "device_id": dev,
            "window_end": g["ts"],
            "win_len": r["cpu_pct"].count().astype("Int64"),
            "cpu_mean": r["cpu_pct"].mean(),
            "cpu_std": r["cpu_pct"].std(ddof=0),
            "cpu_max": r["cpu_pct"].max(),
            "cpu_slope": _rolling_slope(g["cpu_pct"], WIN),
            "mem_mean": r["mem_pct"].mean(),
            "mem_slope": _rolling_slope(g["mem_pct"], WIN),
            "temp_mean": r["temp_c"].mean(),
            "temp_max": r["temp_c"].max(),
            "temp_slope": _rolling_slope(g["temp_c"], WIN),
            "disk_io_mean": r["disk_io_mb"].mean(),
            "net_mean": r["net_kbps"].mean(),
            # 网络掉零：窗口内接近 0 的比例（断流最直接的表征）
            "net_zero_ratio": g["net_kbps"].rolling(WIN, min_periods=WIN)
                                .apply(lambda s: float((s <= 5).mean()), raw=True),
        })
        feat["window_start"] = feat["window_end"] - pd.Timedelta(
            minutes=config.PERIOD_MIN * (WIN - 1))
        feat["fault_type"] = g["fault_type"].to_numpy()
        # 缓冲期标记：过去 2 小时内出现过故障（含当前时刻）。
        # 故障结束后特征仍有残留，这些样本既不能当"干净正常"训练，评估时也不该算误报。
        feat["near_fault"] = (g["fault_type"] != "normal").rolling(
            WIN, min_periods=1).max().astype(int).to_numpy()
        feat["err_log_count"] = 0
        feat["warn_log_count"] = 0
        frames.append(feat)

    feats = pd.concat(frames, ignore_index=True)
    feats = feats.dropna(subset=["cpu_slope", "mem_slope", "temp_slope", "net_zero_ratio"])

    # 合并日志计数（按设备 + 时刻精确匹配；无日志记为 0）
    feats = feats.merge(log_cnt, left_on=["device_id", "window_end"],
                        right_on=["device_id", "ts"], how="left")
    feats["err_log_count"] = feats["err"].fillna(0).astype(int)
    feats["warn_log_count"] = feats["warn"].fillna(0).astype(int)
    feats["is_fault"] = (feats["fault_type"] != "normal").astype(int)

    cols = (["device_id", "window_start", "window_end", "win_len"] + config.FEATURE_COLS +
            ["is_fault", "near_fault", "fault_type"])
    return feats[cols].sort_values(["device_id", "window_end"]).reset_index(drop=True)


def save_to_db(feats: pd.DataFrame) -> None:
    ph = "%s" if config.DB_TYPE == "mysql" else "?"
    fields = ["device_id", "window_start", "window_end", "win_len"] + config.FEATURE_COLS + \
             ["is_fault", "near_fault", "fault_type"]
    dao.execute("DELETE FROM feature_window")
    rows = [
        (r.device_id,
         r.window_start.strftime("%Y-%m-%d %H:%M:%S"),
         r.window_end.strftime("%Y-%m-%d %H:%M:%S"),
         int(r.win_len), *[float(getattr(r, c)) for c in config.FEATURE_COLS],
         int(r.is_fault), int(r.near_fault), r.fault_type)
        for r in feats.itertuples(index=False)
    ]
    dao.executemany(
        f"INSERT INTO feature_window ({', '.join(fields)}) VALUES ({', '.join([ph] * len(fields))})",
        rows,
    )
    print(f"[etl] feature_window 写入 {len(rows)} 行，故障窗口占比 "
          f"{feats['is_fault'].mean():.2%}")


def main() -> None:
    feats = build_features()
    save_to_db(feats)
    out = config.ARTIFACT_DIR / "feature_window.csv"
    feats.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"[etl] 特征明细留档 {out}")
    print(f"[etl] 特征列 {len(config.FEATURE_COLS)} 个：{', '.join(config.FEATURE_COLS)}")


if __name__ == "__main__":
    main()
