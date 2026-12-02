"""全局配置：数据规模、模型超参、数据库连接。所有脚本共用。"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ARTIFACT_DIR = BASE_DIR / "artifacts"
ARTIFACT_DIR.mkdir(exist_ok=True)

# ---------------- 数据库 ----------------
DB_TYPE = os.getenv("DB_TYPE", "sqlite").lower()      # sqlite | mysql
SQLITE_PATH = Path(os.getenv("SQLITE_PATH", ARTIFACT_DIR / "monitor.db"))
MYSQL_CONF = {
    "host": os.getenv("MYSQL_HOST", "127.0.0.1"),
    "port": int(os.getenv("MYSQL_PORT", 3306)),
    "user": os.getenv("MYSQL_USER", "root"),
    "password": os.getenv("MYSQL_PASSWORD", "123456"),
    "database": os.getenv("MYSQL_DB", "monitor_db"),
    "charset": "utf8mb4",
}

# ---------------- 数据生成 ----------------
DEVICE_COUNT = 6            # 设备台数
DAYS = 30                   # 采集天数
PERIOD_MIN = 10             # 采样周期（分钟）
SEED = 20261116

# ---------------- 特征与模型 ----------------
SEQ_LEN = 36                # 每个样本的窗口长度（36 * 10min = 6 小时上下文）
HIDDEN_DIM = 32             # LSTM 隐层维度
LATENT_DIM = 16             # 编码器输出的瓶颈维度
NUM_LAYERS = 1
EPOCHS = 40
BATCH_SIZE = 128
LR = 1e-3
TRAIN_RATIO = 0.8           # 按时间顺序切分，前 80% 训练
THRESHOLD_PERCENTILE = 99.0 # 阈值取正常样本重构误差的 99 分位（另有 F1 搜索对照）
FEATURE_COLS = [
    "cpu_mean", "cpu_std", "cpu_max", "cpu_slope",
    "mem_mean", "mem_slope",
    "temp_mean", "temp_max", "temp_slope",
    "disk_io_mean", "net_mean", "net_zero_ratio",
    "err_log_count", "warn_log_count",
]
