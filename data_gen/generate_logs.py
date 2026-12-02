"""数据生成器：模拟 6 台设备的运行指标与日志，并注入 5 类典型故障。

为什么要"造数据"：真实机房监控数据涉及隐私与安全，且难以同时拿到精确的
故障时间标签。本生成器的故障模式参考常见运维故障的指标形态，可复现、可评估。

输出：
  - sensor_reading 表（每 10 分钟一条，含 cpu/mem/temp/disk/net，及真值 fault_type）
  - log_event 表（正常少量 INFO，故障期 WARN/ERROR 显著增多）
  - artifacts/sensor_readings.csv（留档，供报告作图）

用法：python -m data_gen.generate_logs
"""
from __future__ import annotations

import argparse
import math
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from db import db as dao
from db.init_db import DEVICES

# ---------------------------------------------------------------- 故障模式定义
FAULT_TYPES = {
    "cpu_spike":    "CPU 突升",        # 单点/短时高负载
    "mem_leak":     "内存泄漏",        # 内存持续爬升
    "temp_rise":    "散热异常温升",    # 温度持续升高
    "io_block":     "磁盘 IO 阻塞",    # IO 飙高 + 网络被压制
    "net_dropout":  "网络断流",        # 流量掉零
}

LOG_TEMPLATES = {
    "normal": [
        ("INFO", "heartbeat", "{dev} normal heartbeat, load {cpu:.0f}%"),
        ("INFO", "cron", "{dev} scheduled job finished"),
        ("INFO", "api", "{dev} 200 OK /api/status in {n}ms"),
    ],
    "cpu_spike": [
        ("WARN", "scheduler", "{dev} CPU load {cpu:.0f}% exceeds 80% threshold"),
        ("ERROR", "worker", "{dev} task queue backlog, waiting {n}ms"),
    ],
    "mem_leak": [
        ("WARN", "memory", "{dev} memory usage {mem:.0f}% increasing steadily"),
        ("ERROR", "memory", "{dev} memory reclaim slow, oom-risk"),
    ],
    "temp_rise": [
        ("WARN", "thermal", "{dev} temperature {temp:.1f}C above 55C"),
        ("ERROR", "thermal", "{dev} fan speed lower than expected"),
    ],
    "io_block": [
        ("ERROR", "disk", "{dev} disk IO wait timeout, {n}ms avg"),
        ("WARN", "disk", "{dev} write queue full"),
    ],
    "net_dropout": [
        ("ERROR", "network", "{dev} packet loss detected, timeout"),
        ("WARN", "network", "{dev} link down, retry"),
    ],
}


def build_timeline(now: datetime | None = None) -> list[str]:
    """生成等间隔时间轴：最近 DAYS 天，按 PERIOD_MIN 分钟采样。"""
    now = now or datetime.now()
    end = now.replace(second=0, microsecond=0)
    end -= timedelta(minutes=end.minute % config.PERIOD_MIN)
    start = end - timedelta(days=config.DAYS - 1)
    n = int((end - start).total_seconds() // (config.PERIOD_MIN * 60)) + 1
    return [(start + timedelta(minutes=config.PERIOD_MIN * i)).strftime("%Y-%m-%d %H:%M:%S")
            for i in range(n)]


def device_baseline(device_id: str) -> dict[str, float]:
    """每台设备的基线水平：同型号设备也有个体差异。"""
    spec = {
        "SRV-A01": dict(cpu=34, mem=52, temp=44, disk=6, net=900),
        "SRV-A02": dict(cpu=38, mem=60, temp=46, disk=8, net=1200),
        "SRV-A03": dict(cpu=28, mem=45, temp=41, disk=4, net=600),
        "DB-B01": dict(cpu=42, mem=68, temp=48, disk=14, net=700),
        "GW-C01": dict(cpu=22, mem=36, temp=39, disk=2, net=1800),
        "SEN-D01": dict(cpu=12, mem=28, temp=36, disk=1, net=200),
    }
    return spec[device_id]


def plan_faults(device_ids: list[str], n_points: int, rng: np.random.Generator) -> list[dict]:
    """为每台设备随机安排若干次故障；不同类型对应不同持续时长。"""
    dur_range = {                # 每次故障持续点数（1 点 = 10 分钟）
        "cpu_spike": (6, 18),
        "mem_leak": (24, 48),
        "temp_rise": (18, 36),
        "io_block": (12, 30),
        "net_dropout": (12, 24),
    }
    events = []
    types = list(FAULT_TYPES.keys())
    for dev in device_ids:
        # 每台设备 7~9 次故障，类型轮转 + 打乱，保证 5 类都出现过
        order = []
        while len(order) < 8:
            order.extend(rng.permutation(types).tolist())
        order = order[:8]
        # 故障之间留出足够间隔，避免重叠
        slots = np.sort(rng.choice(np.arange(40, n_points - 60), size=len(order), replace=False))
        for t, s in zip(order, slots):
            dur = int(rng.integers(*dur_range[t]))
            events.append({"device_id": dev, "start_idx": int(s), "length": dur, "fault_type": t})
    # 额外安排：保证测试时间段（最后 20%）覆盖全部 5 类故障，否则评估不全面；
    # 并把最后 12 小时铺满，确保"近 24h 告警"看板有真实数据。
    test_start = int(n_points * 0.80) + 20
    span = max(n_points - 20 - test_start, 50)
    for k, t in enumerate(types):
        for j in range(2):
            dur = int(rng.integers(*dur_range[t]))
            pos = test_start + int(span * (k * 2 + j) / 10.0)
            dev = device_ids[(k * 2 + j) % len(device_ids)]
            events.append({"device_id": dev, "start_idx": min(pos, n_points - dur - 5),
                           "length": dur, "fault_type": t})
    for dev, t in zip(device_ids[:3], ["cpu_spike", "mem_leak", "net_dropout"]):
        dur = int(rng.integers(*dur_range[t]))
        events.append({"device_id": dev, "start_idx": n_points - dur - 12,
                       "length": dur, "fault_type": t})
    return events


def generate(now: datetime | None = None) -> tuple[pd.DataFrame, list[tuple]]:
    rng = np.random.default_rng(config.SEED)
    ts_list = build_timeline(now)
    n = len(ts_list)
    device_ids = [d[0] for d in DEVICES]

    print(f"[gen] 时间轴 {ts_list[0]} → {ts_list[-1]}，共 {n} 点 × {len(device_ids)} 台设备")

    events = plan_faults(device_ids, n, rng)
    fault_map: dict[str, dict[int, str]] = {}          # device -> {idx: fault_type}
    for e in events:
        s, L = e["start_idx"], e["length"]
        fault_map.setdefault(e["device_id"], {})
        for i in range(s, min(s + L, n)):
            fault_map[e["device_id"]][i] = e["fault_type"]
    print(f"[gen] 注入故障事件 {len(events)} 次，覆盖故障点 "
          f"{sum(len(v) for v in fault_map.values())} 个")

    rows, logs = [], []
    for dev in device_ids:
        base = device_baseline(dev)
        fmap = fault_map.get(dev, {})
        ou_cpu = ou_mem = ou_net = 0.0          # 一阶自回归噪声状态，保证曲线连续
        mem_leak_offset = 0.0
        for i, ts in enumerate(ts_list):
            hour = int(ts[11:13])
            # 日周期：工作时间负载高，夜间低
            diurnal = math.sin((hour - 6) / 24 * 2 * math.pi) * 0.5 + 0.5   # 0~1
            weekend = 0.85 if datetime.strptime(ts[:10], "%Y-%m-%d").weekday() >= 5 else 1.0

            ou_cpu = 0.7 * ou_cpu + rng.normal(0, 2.0)
            ou_mem = 0.8 * ou_mem + rng.normal(0, 1.2)
            ou_net = 0.6 * ou_net + rng.normal(0, 40)

            cpu = base["cpu"] * (0.75 + 0.5 * diurnal) * weekend + ou_cpu + rng.normal(0, 1.5)
            mem = base["mem"] + ou_mem + 6 * diurnal + rng.normal(0, 0.8) + mem_leak_offset
            temp = base["temp"] + 4 * diurnal + 0.35 * (cpu - base["cpu"]) + rng.normal(0, 0.6)
            disk = max(0.0, base["disk"] + rng.normal(0, 1.2) + 1.5 * diurnal)
            net = max(0.0, base["net"] * (0.6 + 0.6 * diurnal) + ou_net + rng.normal(0, 30))

            ft = fmap.get(i, "normal")
            if ft == "cpu_spike":
                cpu += rng.uniform(45, 58)               # 突升到 85% 以上
                temp += rng.uniform(2, 5)
                net *= 0.6
            elif ft == "mem_leak":
                mem_leak_offset += 0.9                   # 每点缓慢爬升
                mem += mem_leak_offset
                cpu += 3
            elif ft == "temp_rise":
                temp += rng.uniform(9, 14) + 0.15 * mem_leak_offset
                cpu += 5
            elif ft == "io_block":
                disk += rng.uniform(25, 40)              # IO 被打满
                cpu += rng.uniform(8, 15)                # IO 等待抬升 CPU
                net *= 0.7                               # 请求被压制，流量下降
            elif ft == "net_dropout":
                net = 0.0 if rng.random() < 0.8 else net * 0.15
            else:
                mem_leak_offset = max(0.0, mem_leak_offset - 0.4)   # 故障结束后内存回落

            cpu = float(np.clip(cpu, 1, 99.5))
            mem = float(np.clip(mem, 5, 99.5))
            temp = float(np.clip(temp, 25, 95))
            disk = float(np.clip(disk, 0, 400))
            net = float(np.clip(net, 0, 5000))

            rows.append((dev, ts, round(cpu, 2), round(mem, 2), round(temp, 2),
                         round(disk, 2), round(net, 1), ft))

            # ---- 日志：正常点 15% 概率出 INFO；故障点 55% 概率出 WARN/ERROR
            if ft == "normal":
                if rng.random() < 0.15:
                    level, module, tpl = LOG_TEMPLATES["normal"][int(rng.integers(0, 3))]
                    logs.append((dev, ts, level, module,
                                 tpl.format(dev=dev, cpu=cpu, mem=mem, n=int(rng.integers(5, 800))), ft))
            else:
                if rng.random() < 0.55:
                    msgs = LOG_TEMPLATES[ft]
                    level, module, tpl = msgs[int(rng.integers(0, len(msgs)))]
                    logs.append((dev, ts, level, module,
                                 tpl.format(dev=dev, cpu=cpu, mem=mem, temp=temp,
                                            n=int(rng.integers(800, 9000))), ft))

    df = pd.DataFrame(rows, columns=["device_id", "ts", "cpu_pct", "mem_pct", "temp_c",
                                     "disk_io_mb", "net_kbps", "fault_type"])
    return df, logs


def save_to_db(df: pd.DataFrame, logs: list[tuple]) -> None:
    ph = "%s" if config.DB_TYPE == "mysql" else "?"
    dao.execute("DELETE FROM sensor_reading")
    dao.execute("DELETE FROM log_event")
    dao.executemany(
        f"INSERT INTO sensor_reading (device_id, ts, cpu_pct, mem_pct, temp_c, disk_io_mb, net_kbps, fault_type) "
        f"VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})",
        df.itertuples(index=False, name=None),
    )
    dao.executemany(
        f"INSERT INTO log_event (device_id, ts, level, module, message, fault_type) "
        f"VALUES ({ph},{ph},{ph},{ph},{ph},{ph})",
        logs,
    )
    print(f"[save] sensor_reading {len(df)} 行, log_event {len(logs)} 行")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of", default=None, metavar="\"YYYY-MM-DD HH:MM\"",
                    help="冻结时间轴终点（精确到 10 分钟）。用于复现报告数字："
                         "不指定时取当前时间，换一天重跑数据会整体平移。")
    args = ap.parse_args()
    now = None
    if args.as_of:
        try:
            now = datetime.strptime(args.as_of, "%Y-%m-%d %H:%M")
        except ValueError:
            raise SystemExit("--as-of 格式应为 \"YYYY-MM-DD HH:MM\"")
        print(f"[gen] 冻结时间轴终点 = {now:%Y-%m-%d %H:%M}（结果可复现）")
    df, logs = generate(now)
    save_to_db(df, logs)
    csv_path = config.ARTIFACT_DIR / "sensor_readings.csv"
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")
    print(f"[save] 原始数据留档 {csv_path}")

    # 故障分布统计，写进报告即可直接引用
    dist = df.groupby("fault_type").size().to_dict()
    total = len(df)
    print("[stat] 故障点分布：")
    for k, v in dist.items():
        print(f"       {k:12s} {v:6d} 点  ({v / total:.2%})")


if __name__ == "__main__":
    main()
