-- =====================================================================
-- 设备日志异常检测系统 · 数据库结构（SQLite 版，开箱即用）
-- 课程：数据库应用设计 / 神经网络  综合大作业
-- 说明：SQLite 无存储过程，MySQL 版（schema_mysql.sql）另提供 procedure 与 function
-- 执行：python -m db.init_db 或 sqlite3 artifacts/monitor.db < db/schema_sqlite.sql
-- =====================================================================
PRAGMA foreign_keys = ON;

DROP TABLE IF EXISTS maintenance_record;
DROP TABLE IF EXISTS alert;
DROP TABLE IF EXISTS anomaly;
DROP TABLE IF EXISTS model_run;
DROP TABLE IF EXISTS feature_window;
DROP TABLE IF EXISTS log_event;
DROP TABLE IF EXISTS sensor_reading;
DROP TABLE IF EXISTS device;

-- ---------------------------------------------------------------- 1. 设备主表
CREATE TABLE device (
    device_id    TEXT PRIMARY KEY,              -- 设备编号，如 SRV-A01
    device_name  TEXT NOT NULL,                 -- 设备名称
    device_type  TEXT NOT NULL,                 -- 类型：server / gateway / sensor
    location     TEXT,                          -- 机房位置
    ip_addr      TEXT,
    status       TEXT NOT NULL DEFAULT 'online' -- online / offline / maintenance
                 CHECK (status IN ('online','offline','maintenance')),
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- ---------------------------------------------------------------- 2. 时序读数表（宽表）
CREATE TABLE sensor_reading (
    reading_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id   TEXT NOT NULL REFERENCES device(device_id) ON DELETE CASCADE,
    ts          TEXT NOT NULL,                  -- 采集时刻，YYYY-MM-DD HH:MM:SS
    cpu_pct     REAL,                           -- CPU 使用率 %
    mem_pct     REAL,                           -- 内存使用率 %
    temp_c      REAL,                           -- 温度 ℃
    disk_io_mb  REAL,                           -- 磁盘 IO MB/s
    net_kbps    REAL,                           -- 网络流量 kbps
    fault_type  TEXT NOT NULL DEFAULT 'normal', -- 真值标签（仅用于评估，生产环境不可得）
    CHECK (cpu_pct BETWEEN 0 AND 100),
    CHECK (mem_pct BETWEEN 0 AND 100)
);
CREATE UNIQUE INDEX ux_reading_device_ts ON sensor_reading (device_id, ts);
CREATE INDEX ix_reading_ts ON sensor_reading (ts);

-- ---------------------------------------------------------------- 3. 日志事件表
CREATE TABLE log_event (
    log_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id   TEXT NOT NULL REFERENCES device(device_id) ON DELETE CASCADE,
    ts          TEXT NOT NULL,
    level       TEXT NOT NULL CHECK (level IN ('INFO','WARN','ERROR')),
    module      TEXT,                           -- 产生日志的模块
    message     TEXT NOT NULL,
    fault_type  TEXT NOT NULL DEFAULT 'normal'
);
CREATE INDEX ix_log_device_ts ON log_event (device_id, ts);
CREATE INDEX ix_log_level_ts  ON log_event (level, ts);

-- ---------------------------------------------------------------- 4. 滑窗特征表（ETL 产物，模型输入）
CREATE TABLE feature_window (
    window_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id     TEXT NOT NULL REFERENCES device(device_id) ON DELETE CASCADE,
    window_start  TEXT NOT NULL,
    window_end    TEXT NOT NULL,
    win_len       INTEGER NOT NULL,             -- 窗口内采样点数
    cpu_mean      REAL, cpu_std REAL, cpu_max REAL, cpu_slope REAL,
    mem_mean      REAL, mem_slope REAL,
    temp_mean     REAL, temp_max REAL, temp_slope REAL,
    disk_io_mean  REAL,
    net_mean      REAL, net_zero_ratio REAL,    -- 网络掉零比例（断流特征）
    err_log_count INTEGER DEFAULT 0,
    warn_log_count INTEGER DEFAULT 0,
    is_fault      INTEGER NOT NULL DEFAULT 0,   -- 真值：当前时刻是否故障
    near_fault    INTEGER NOT NULL DEFAULT 0,   -- 缓冲区：过去 2 小时内是否出现过故障
    fault_type    TEXT DEFAULT 'normal'
);
CREATE UNIQUE INDEX ux_window_device_start ON feature_window (device_id, window_start);

-- ---------------------------------------------------------------- 5. 训练批次表（模型元数据落库）
CREATE TABLE model_run (
    run_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    model_name      TEXT NOT NULL,
    model_type      TEXT NOT NULL,              -- LSTM-AE / GRU-AE / ...
    seq_len         INTEGER NOT NULL,
    hidden_dim      INTEGER NOT NULL,
    epochs          INTEGER NOT NULL,
    batch_size      INTEGER NOT NULL,
    learning_rate   REAL NOT NULL,
    train_loss      REAL,
    threshold       REAL,                        -- 异常判定阈值（重构误差）
    val_f1          REAL,
    val_auc         REAL,
    model_path      TEXT,
    scaler_path     TEXT,
    trained_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    note            TEXT
);

-- ---------------------------------------------------------------- 6. 异常检测结果表
CREATE TABLE anomaly (
    anomaly_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    window_id     INTEGER NOT NULL REFERENCES feature_window(window_id) ON DELETE CASCADE,
    device_id     TEXT NOT NULL REFERENCES device(device_id) ON DELETE CASCADE,
    window_start  TEXT NOT NULL,
    score         REAL NOT NULL,                -- 重构误差
    threshold     REAL NOT NULL,
    is_anomaly    INTEGER NOT NULL DEFAULT 0,   -- 1 = 判为异常
    true_label    TEXT,                         -- 真值（评估用）
    near_fault    INTEGER DEFAULT 0,            -- 缓冲期内（评估误报时忽略）
    run_id        INTEGER REFERENCES model_run(run_id),
    detected_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE UNIQUE INDEX ux_anomaly_window_run ON anomaly (window_id, run_id);
CREATE INDEX ix_anomaly_device_start ON anomaly (device_id, window_start);

-- ---------------------------------------------------------------- 7. 告警表
CREATE TABLE alert (
    alert_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    anomaly_id  INTEGER NOT NULL UNIQUE REFERENCES anomaly(anomaly_id) ON DELETE CASCADE,
    device_id   TEXT NOT NULL REFERENCES device(device_id),
    severity    TEXT NOT NULL CHECK (severity IN ('critical','major','minor')),
    status      TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','ack','closed')),
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    ack_by      TEXT,
    closed_at   TEXT,
    remark      TEXT
);
CREATE INDEX ix_alert_status ON alert (status, created_at);

-- ---------------------------------------------------------------- 8. 运维处理记录表
CREATE TABLE maintenance_record (
    record_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id    TEXT NOT NULL REFERENCES device(device_id),
    alert_id     INTEGER REFERENCES alert(alert_id) ON DELETE SET NULL,
    engineer     TEXT NOT NULL,
    action       TEXT NOT NULL,                 -- 处理动作：重启服务 / 扩容 / 更换风扇 ...
    cost_minutes INTEGER DEFAULT 0,
    finished_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    result       TEXT                           -- resolved / false_positive
);

-- ================================================================ 视图
-- 设备健康概览：最新读数 + 近 24h 异常数
DROP VIEW IF EXISTS v_device_health;
CREATE VIEW v_device_health AS
SELECT d.device_id,
       d.device_name,
       d.location,
       d.status,
       r.ts AS latest_ts,
       r.cpu_pct, r.mem_pct, r.temp_c, r.net_kbps,
       COALESCE(a.anomaly_cnt, 0) AS anomaly_24h,
       ROUND(100 - MIN(60, 5 * COALESCE(a.anomaly_cnt, 0)) - 0.5 * COALESCE(r.cpu_pct, 0), 1)
           AS health_score
FROM device d
LEFT JOIN (
    SELECT device_id, MAX(ts) AS ts
    FROM sensor_reading GROUP BY device_id
) t ON t.device_id = d.device_id
LEFT JOIN sensor_reading r ON r.device_id = t.device_id AND r.ts = t.ts
LEFT JOIN (
    SELECT device_id, COUNT(*) AS anomaly_cnt
    FROM anomaly
    WHERE is_anomaly = 1
      -- 以"数据最后时刻"为基准而不是墙上时钟：服务停机后回放、离线演示、
      -- 或录屏隔天才跑，看板的"近 24h"仍然有数据，不会因为数据过期而全变 0。
      AND window_start >= datetime((SELECT MAX(window_end) FROM feature_window), '-1 day')
    GROUP BY device_id
) a ON a.device_id = d.device_id;

-- 待处理告警清单（含异常分与判定倍数）
DROP VIEW IF EXISTS v_pending_alert;
CREATE VIEW v_pending_alert AS
SELECT al.alert_id, al.device_id, d.device_name, d.location,
       al.severity, al.status, al.created_at,
       an.window_start, ROUND(an.score, 4) AS score,
       ROUND(an.threshold, 4) AS threshold,
       ROUND(an.score / NULLIF(an.threshold, 0), 2) AS score_ratio,
       an.true_label
FROM alert al
JOIN device d ON d.device_id = al.device_id
JOIN anomaly an ON an.anomaly_id = al.anomaly_id
WHERE al.status = 'pending'
ORDER BY al.created_at DESC;

-- 检测效果日统计（按天统计召回、误报，供报告与看板）
DROP VIEW IF EXISTS v_detect_daily;
CREATE VIEW v_detect_daily AS
SELECT substr(an.window_start, 1, 10) AS day,
       COUNT(*) AS windows,
       SUM(an.is_anomaly) AS flagged,
       SUM(fw.is_fault) AS real_faults,
       SUM(CASE WHEN an.is_anomaly = 1 AND fw.is_fault = 1 THEN 1 ELSE 0 END) AS tp,
       SUM(CASE WHEN an.is_anomaly = 1 AND fw.is_fault = 0 THEN 1 ELSE 0 END) AS fp,
       SUM(CASE WHEN an.is_anomaly = 0 AND fw.is_fault = 1 THEN 1 ELSE 0 END) AS fn
FROM anomaly an
JOIN feature_window fw ON fw.window_id = an.window_id
GROUP BY day;

-- ================================================================ 触发器
-- T1：插入异常结果且判为异常时，自动生成告警（severity 按倍数分级）
--     抑制规则：同一设备 60 分钟内已有未闭环告警则不再重复告警，
--     即"持续型故障只报一次"，避免同一故障每分钟刷屏。
--     注意：不能用 near_fault 过滤 —— 真故障窗口的 near_fault 必然为 1，会误伤。
DROP TRIGGER IF EXISTS trg_anomaly_to_alert;
CREATE TRIGGER trg_anomaly_to_alert
AFTER INSERT ON anomaly
WHEN NEW.is_anomaly = 1
 AND NOT EXISTS (
     SELECT 1
     FROM alert al
     JOIN anomaly a2 ON a2.anomaly_id = al.anomaly_id
     WHERE al.device_id = NEW.device_id
       AND al.status IN ('pending','ack')
       AND a2.window_start > datetime(NEW.window_start, '-60 minutes')
       AND a2.window_start <= NEW.window_start
 )
BEGIN
    INSERT INTO alert (anomaly_id, device_id, severity, status, created_at)
    VALUES (
        NEW.anomaly_id,
        NEW.device_id,
        CASE
            WHEN NEW.score >= 1.5 * NEW.threshold THEN 'critical'
            WHEN NEW.score >= 1.2 * NEW.threshold THEN 'major'
            ELSE 'minor'
        END,
        'pending',
        datetime('now', 'localtime')
    );
END;

-- T2：告警关闭时自动补写 closed_at，避免人工漏填
DROP TRIGGER IF EXISTS trg_alert_close_stamp;
CREATE TRIGGER trg_alert_close_stamp
AFTER UPDATE OF status ON alert
WHEN NEW.status = 'closed' AND NEW.closed_at IS NULL
BEGIN
    UPDATE alert SET closed_at = datetime('now', 'localtime')
    WHERE alert_id = NEW.alert_id;
END;

-- T3：运维处理完成后，若该告警仍为 pending/ack，自动关闭告警（业务闭环）
DROP TRIGGER IF EXISTS trg_maintenance_close_alert;
CREATE TRIGGER trg_maintenance_close_alert
AFTER INSERT ON maintenance_record
WHEN NEW.alert_id IS NOT NULL
BEGIN
    UPDATE alert
    SET status = 'closed',
        closed_at = COALESCE(closed_at, datetime('now', 'localtime')),
        remark = COALESCE(NEW.action, remark)
    WHERE alert_id = NEW.alert_id
      AND status <> 'closed';
END;
