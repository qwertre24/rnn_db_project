"""运维处理模拟：把历史告警"处理掉"，只留最近 12 小时的待办，让业务闭环真实可看。

这一步同时演示两个数据库知识点：
  1. 触发器 trg_maintenance_close_alert：插入处理记录后自动关闭告警，不用应用层再写一次；
  2. 误报（true_label='normal'）也会被记录为 result='false_positive'，
     系统据此统计误报率 —— 这是模型迭代的依据。

用法：python -m data_gen.simulate_ops
"""
from __future__ import annotations

import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from db import db as dao

PH = "%s" if config.DB_TYPE == "mysql" else "?"

ENGINEERS = ["张工", "李工", "王工", "值班-赵", "值班-陈"]
ACTIONS = {
    "cpu_spike": ["重启异常进程并限流", "扩容 CPU 配额", "排查定时任务冲突"],
    "mem_leak": ["重启服务释放内存", "定位泄漏模块并打补丁", "调大 JVM 堆并观察"],
    "temp_rise": ["清理机柜风道", "更换故障风扇", "降低机房环境温度"],
    "io_block": ["迁移热点数据", "扩容磁盘并重建索引", "限流批量写入任务"],
    "net_dropout": ["检查交换机端口", "更换光纤模块", "调整负载均衡策略"],
    "normal": ["复核后判定为误报，未做处理", "现场检查设备运行正常"],
}


def main() -> None:
    rng = random.Random(config.SEED)
    # "最近 12 小时"同样锚定数据最后时刻，而不是墙上时钟：
    # 否则同一天上午跑和下午跑，被判为"历史告警"的范围不同，处置记录数会变。
    latest = dao.query_one("SELECT MAX(window_end) AS t FROM feature_window")
    now = (datetime.strptime(str(latest["t"])[:19], "%Y-%m-%d %H:%M:%S")
           if latest and latest["t"] else datetime.now())
    cutoff = now - timedelta(hours=12)
    alerts = dao.query(
        "SELECT al.alert_id, al.device_id, al.severity, an.window_start, an.true_label, "
        "an.near_fault "
        "FROM alert al JOIN anomaly an ON an.anomaly_id = al.anomaly_id "
        "WHERE al.status = 'pending'"
    )
    if not alerts:
        print("[ops] 没有待处理告警，请先运行 python -m model.predict")
        return

    records, acked, residue = [], 0, 0
    recent = []
    for a in alerts:
        ws = a["window_start"]
        ws_dt = datetime.strptime(str(ws)[:19], "%Y-%m-%d %H:%M:%S")
        if ws_dt >= cutoff:
            recent.append(a)
            continue
        # 历史告警：记录处理动作（触发器随后关闭该告警）
        label = a["true_label"] or "normal"
        action = rng.choice(ACTIONS.get(label, ACTIONS["normal"]))
        # 误报口径与模型评估保持一致：只有"当前正常且近 2 小时无故障"的窗口才算误报。
        # 故障刚结束的残留窗口（near_fault=1）说明告警来得偏晚，属于另一类问题，
        # 单独计数，不能混进误报率里——否则同一个模型会算出两套互相矛盾的误报率。
        if label == "normal" and int(a["near_fault"] or 0) == 0:
            result = "false_positive"
        else:
            result = "resolved"
        if label == "normal" and int(a["near_fault"] or 0) == 1:
            residue += 1
        cost = rng.choice([5, 10, 15, 20, 30, 45, 60])
        records.append((a["device_id"], a["alert_id"], rng.choice(ENGINEERS),
                        action, cost, result))
        records[-1] = records[-1] + (ws_dt.strftime("%Y-%m-%d %H:%M:%S"),)

    if records:
        dao.executemany(
            f"INSERT INTO maintenance_record (device_id, alert_id, engineer, action, "
            f"cost_minutes, result, finished_at) VALUES ({PH},{PH},{PH},{PH},{PH},{PH},{PH})",
            records,
        )
    # 最近 12 小时的告警里，抽一部分"已接单未闭环"（ack），其余保持 pending
    for a in recent:
        if rng.random() < 0.35:
            dao.execute(
                f"UPDATE alert SET status = 'ack', ack_by = {PH} WHERE alert_id = {PH}",
                (rng.choice(ENGINEERS), a["alert_id"]),
            )
            acked += 1

    closed = dao.query_one("SELECT COUNT(*) AS n FROM alert WHERE status='closed'")["n"]
    pending = dao.query_one("SELECT COUNT(*) AS n FROM alert WHERE status='pending'")["n"]
    ack = dao.query_one("SELECT COUNT(*) AS n FROM alert WHERE status='ack'")["n"]
    # 误报数从"本次插入的记录"里数，不查全表：
    # maintenance_record 的 alert_id 是 ON DELETE SET NULL，历史记录会保留，
    # 查全表会把上一次推理留下的孤儿记录也算进来（实测会算到 100% 以上）。
    false_pos = sum(1 for r in records if r[5] == "false_positive")
    print(f"[ops] 处理记录 {len(records)} 条，转 ack {acked} 条")
    print(f"[ops] 告警状态：closed={closed}  ack={ack}  pending={pending}")
    print(f"[ops] 其中判为误报 {false_pos} 条，误报率 "
          f"{false_pos / max(len(records), 1):.1%}（与模型评估同口径：排除缓冲期残留）")
    if residue:
        print(f"[ops] 另有 {residue} 条告警落在故障恢复期（near_fault=1），"
              f"算『告警偏晚』，不计入误报")


if __name__ == "__main__":
    main()
