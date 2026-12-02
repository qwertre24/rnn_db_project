-- =====================================================================
-- 设备日志异常检测系统 · 数据库结构（MySQL 8.0 版）
-- 与 SQLite 版的差异：AUTO_INCREMENT、DATETIME 类型、CHECK 约束、
--                    存储过程 sp_device_stats、函数 fn_health_score、
--                    事件调度 ev_purge_old_anomaly（可选，需开启 event_scheduler）
-- 执行：mysql -u root -p < db/schema_mysql.sql
-- =====================================================================
CREATE DATABASE IF NOT EXISTS monitor_db
    DEFAULT CHARACTER SET utf8mb4
    COLLATE utf8mb4_general_ci;
USE monitor_db;
SET FOREIGN_KEY_CHECKS = 0;
DROP TABLE IF EXISTS maintenance_record, alert, anomaly, model_run,
                     feature_window, log_event, sensor_reading, device;
SET FOREIGN_KEY_CHECKS = 1;

CREATE TABLE device (
    device_id   VARCHAR(32) PRIMARY KEY,
    device_name VARCHAR(64) NOT NULL,
    device_type VARCHAR(20) NOT NULL,
    location    VARCHAR(64),
    ip_addr     VARCHAR(32),
    status      ENUM('online','offline','maintenance') NOT NULL DEFAULT 'online',
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE sensor_reading (
    reading_id  BIGINT PRIMARY KEY AUTO_INCREMENT,
    device_id   VARCHAR(32) NOT NULL,
    ts          DATETIME NOT NULL,
    cpu_pct     DECIMAL(5,2),
    mem_pct     DECIMAL(5,2),
    temp_c      DECIMAL(5,2),
    disk_io_mb  DECIMAL(8,2),
    net_kbps    DECIMAL(10,2),
    fault_type  VARCHAR(32) NOT NULL DEFAULT 'normal',
    CONSTRAINT fk_reading_device FOREIGN KEY (device_id) REFERENCES device(device_id)
        ON DELETE CASCADE,
    CONSTRAINT chk_cpu CHECK (cpu_pct BETWEEN 0 AND 100),
    CONSTRAINT chk_mem CHECK (mem_pct BETWEEN 0 AND 100),
    UNIQUE KEY ux_reading_device_ts (device_id, ts),
    KEY ix_reading_ts (ts)
) ENGINE=InnoDB;

CREATE TABLE log_event (
    log_id     BIGINT PRIMARY KEY AUTO_INCREMENT,
    device_id  VARCHAR(32) NOT NULL,
    ts         DATETIME NOT NULL,
    level      ENUM('INFO','WARN','ERROR') NOT NULL,
    module     VARCHAR(64),
    message    VARCHAR(512) NOT NULL,
    fault_type VARCHAR(32) NOT NULL DEFAULT 'normal',
    CONSTRAINT fk_log_device FOREIGN KEY (device_id) REFERENCES device(device_id)
        ON DELETE CASCADE,
    KEY ix_log_device_ts (device_id, ts),
    KEY ix_log_level_ts (level, ts)
) ENGINE=InnoDB;

CREATE TABLE feature_window (
    window_id     BIGINT PRIMARY KEY AUTO_INCREMENT,
    device_id     VARCHAR(32) NOT NULL,
    window_start  DATETIME NOT NULL,
    window_end    DATETIME NOT NULL,
    win_len       INT NOT NULL,
    cpu_mean      DECIMAL(8,4), cpu_std DECIMAL(8,4), cpu_max DECIMAL(8,4), cpu_slope DECIMAL(10,6),
    mem_mean      DECIMAL(8,4), mem_slope DECIMAL(10,6),
    temp_mean     DECIMAL(8,4), temp_max DECIMAL(8,4), temp_slope DECIMAL(10,6),
    disk_io_mean  DECIMAL(10,4),
    net_mean      DECIMAL(10,4), net_zero_ratio DECIMAL(8,4),
    err_log_count  INT DEFAULT 0,
    warn_log_count INT DEFAULT 0,
    is_fault      TINYINT NOT NULL DEFAULT 0,
    near_fault    TINYINT NOT NULL DEFAULT 0,
    fault_type    VARCHAR(32) DEFAULT 'normal',
    CONSTRAINT fk_win_device FOREIGN KEY (device_id) REFERENCES device(device_id)
        ON DELETE CASCADE,
    UNIQUE KEY ux_window_device_start (device_id, window_start)
) ENGINE=InnoDB;

CREATE TABLE model_run (
    run_id        BIGINT PRIMARY KEY AUTO_INCREMENT,
    model_name    VARCHAR(64) NOT NULL,
    model_type    VARCHAR(32) NOT NULL,
    seq_len       INT NOT NULL,
    hidden_dim    INT NOT NULL,
    epochs        INT NOT NULL,
    batch_size    INT NOT NULL,
    learning_rate DECIMAL(10,6) NOT NULL,
    train_loss    DECIMAL(12,6),
    threshold     DECIMAL(12,6),
    val_f1        DECIMAL(6,4),
    val_auc       DECIMAL(6,4),
    model_path    VARCHAR(256),
    scaler_path   VARCHAR(256),
    trained_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    note          VARCHAR(512)
) ENGINE=InnoDB;

CREATE TABLE anomaly (
    anomaly_id   BIGINT PRIMARY KEY AUTO_INCREMENT,
    window_id    BIGINT NOT NULL,
    device_id    VARCHAR(32) NOT NULL,
    window_start DATETIME NOT NULL,
    score        DECIMAL(12,6) NOT NULL,
    threshold    DECIMAL(12,6) NOT NULL,
    is_anomaly   TINYINT NOT NULL DEFAULT 0,
    true_label   VARCHAR(32),
    near_fault   TINYINT DEFAULT 0,
    run_id       BIGINT,
    detected_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_an_win FOREIGN KEY (window_id) REFERENCES feature_window(window_id) ON DELETE CASCADE,
    CONSTRAINT fk_an_device FOREIGN KEY (device_id) REFERENCES device(device_id) ON DELETE CASCADE,
    CONSTRAINT fk_an_run FOREIGN KEY (run_id) REFERENCES model_run(run_id) ON DELETE SET NULL,
    UNIQUE KEY ux_anomaly_window_run (window_id, run_id),
    KEY ix_anomaly_device_start (device_id, window_start)
) ENGINE=InnoDB;

CREATE TABLE alert (
    alert_id   BIGINT PRIMARY KEY AUTO_INCREMENT,
    anomaly_id BIGINT NOT NULL UNIQUE,
    device_id  VARCHAR(32) NOT NULL,
    severity   ENUM('critical','major','minor') NOT NULL,
    status     ENUM('pending','ack','closed') NOT NULL DEFAULT 'pending',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    ack_by     VARCHAR(64),
    closed_at  DATETIME,
    remark     VARCHAR(256),
    CONSTRAINT fk_alert_an FOREIGN KEY (anomaly_id) REFERENCES anomaly(anomaly_id) ON DELETE CASCADE,
    CONSTRAINT fk_alert_device FOREIGN KEY (device_id) REFERENCES device(device_id),
    KEY ix_alert_status (status, created_at)
) ENGINE=InnoDB;

CREATE TABLE maintenance_record (
    record_id    BIGINT PRIMARY KEY AUTO_INCREMENT,
    device_id    VARCHAR(32) NOT NULL,
    alert_id     BIGINT,
    engineer     VARCHAR(64) NOT NULL,
    action       VARCHAR(256) NOT NULL,
    cost_minutes INT DEFAULT 0,
    finished_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    result       VARCHAR(32),
    CONSTRAINT fk_mr_device FOREIGN KEY (device_id) REFERENCES device(device_id),
    CONSTRAINT fk_mr_alert FOREIGN KEY (alert_id) REFERENCES alert(alert_id) ON DELETE SET NULL
) ENGINE=InnoDB;

-- ================================================================ 视图
CREATE OR REPLACE VIEW v_device_health AS
SELECT d.device_id, d.device_name, d.location, d.status,
       r.ts AS latest_ts, r.cpu_pct, r.mem_pct, r.temp_c, r.net_kbps,
       COALESCE(a.anomaly_24h, 0) AS anomaly_24h,
       ROUND(100 - LEAST(60, 5 * COALESCE(a.anomaly_24h, 0)) - 0.5 * COALESCE(r.cpu_pct, 0), 1) AS health_score
FROM device d
LEFT JOIN (SELECT device_id, MAX(ts) AS ts FROM sensor_reading GROUP BY device_id) t
       ON t.device_id = d.device_id
LEFT JOIN sensor_reading r ON r.device_id = t.device_id AND r.ts = t.ts
LEFT JOIN (
    SELECT device_id, COUNT(*) AS anomaly_24h
    FROM anomaly
    WHERE is_anomaly = 1 AND window_start >= NOW() - INTERVAL 1 DAY
    GROUP BY device_id
) a ON a.device_id = d.device_id;

CREATE OR REPLACE VIEW v_pending_alert AS
SELECT al.alert_id, al.device_id, d.device_name, d.location, al.severity, al.status, al.created_at,
       an.window_start, ROUND(an.score, 4) AS score,
       ROUND(an.threshold, 4) AS threshold,
       ROUND(an.score / NULLIF(an.threshold, 0), 2) AS score_ratio, an.true_label
FROM alert al
JOIN device d  ON d.device_id = al.device_id
JOIN anomaly an ON an.anomaly_id = al.anomaly_id
WHERE al.status = 'pending'
ORDER BY al.created_at DESC;

CREATE OR REPLACE VIEW v_detect_daily AS
SELECT DATE(an.window_start) AS day,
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
DELIMITER $$
DROP TRIGGER IF EXISTS trg_anomaly_to_alert $$
CREATE TRIGGER trg_anomaly_to_alert
AFTER INSERT ON anomaly FOR EACH ROW
BEGIN
    -- 抑制规则：同设备 60 分钟内已有未闭环告警则不重复告警（持续型故障只报一次）
    IF NEW.is_anomaly = 1
       AND NOT EXISTS (SELECT 1 FROM alert al JOIN anomaly a2 ON a2.anomaly_id = al.anomaly_id
                        WHERE al.device_id = NEW.device_id
                          AND al.status IN ('pending','ack')
                          AND a2.window_start > DATE_SUB(NEW.window_start, INTERVAL 60 MINUTE)
                          AND a2.window_start <= NEW.window_start) THEN
        INSERT INTO alert (anomaly_id, device_id, severity, status)
        VALUES (NEW.anomaly_id, NEW.device_id,
                CASE
                    WHEN NEW.score >= 1.5 * NEW.threshold THEN 'critical'
                    WHEN NEW.score >= 1.2 * NEW.threshold THEN 'major'
                    ELSE 'minor'
                END,
                'pending');
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_alert_close_stamp $$
CREATE TRIGGER trg_alert_close_stamp
BEFORE UPDATE ON alert FOR EACH ROW
BEGIN
    IF NEW.status = 'closed' AND NEW.closed_at IS NULL THEN
        SET NEW.closed_at = NOW();
    END IF;
END $$

DROP TRIGGER IF EXISTS trg_maintenance_close_alert $$
CREATE TRIGGER trg_maintenance_close_alert
AFTER INSERT ON maintenance_record FOR EACH ROW
BEGIN
    IF NEW.alert_id IS NOT NULL THEN
        UPDATE alert
           SET status = 'closed',
               closed_at = COALESCE(closed_at, NOW()),
               remark = COALESCE(NEW.action, remark)
         WHERE alert_id = NEW.alert_id AND status <> 'closed';
    END IF;
END $$
DELIMITER ;

-- ================================================================ 存储过程
DELIMITER $$
-- 统计某设备在指定时段内的检测效果（窗口数/异常数/TP/FP/FN/精确率/召回率）
DROP PROCEDURE IF EXISTS sp_device_stats $$
CREATE PROCEDURE sp_device_stats(IN p_device VARCHAR(32), IN p_start DATETIME, IN p_end DATETIME)
BEGIN
    SELECT an.device_id,
           COUNT(*) AS windows,
           SUM(an.is_anomaly) AS flagged,
           SUM(fw.is_fault) AS real_faults,
           SUM(an.is_anomaly = 1 AND fw.is_fault = 1) AS tp,
           SUM(an.is_anomaly = 1 AND fw.is_fault = 0) AS fp,
           SUM(an.is_anomaly = 0 AND fw.is_fault = 1) AS fn,
           ROUND(SUM(an.is_anomaly = 1 AND fw.is_fault = 1)
                 / NULLIF(SUM(an.is_anomaly = 1), 0), 4) AS precision_rate,
           ROUND(SUM(an.is_anomaly = 1 AND fw.is_fault = 1)
                 / NULLIF(SUM(fw.is_fault), 0), 4) AS recall_rate
    FROM anomaly an
    JOIN feature_window fw ON fw.window_id = an.window_id
    WHERE an.device_id = p_device
      AND an.window_start BETWEEN p_start AND p_end;
END $$

-- 健康分函数：近 7 天异常数越多、CPU 越高，分数越低
DROP FUNCTION IF EXISTS fn_health_score $$
CREATE FUNCTION fn_health_score(p_device VARCHAR(32)) RETURNS DECIMAL(5,1)
READS SQL DATA
BEGIN
    DECLARE v_an INT DEFAULT 0;
    DECLARE v_cpu DECIMAL(5,2) DEFAULT 0;
    SELECT COUNT(*) INTO v_an FROM anomaly
     WHERE device_id = p_device AND is_anomaly = 1
       AND window_start >= NOW() - INTERVAL 7 DAY;
    SELECT cpu_pct INTO v_cpu FROM sensor_reading
     WHERE device_id = p_device ORDER BY ts DESC LIMIT 1;
    RETURN GREATEST(0, 100 - LEAST(60, 5 * v_an) - 0.5 * IFNULL(v_cpu, 0));
END $$
DELIMITER ;

-- ================================================================ 事件调度（可选）
-- 每天 02:00 清理 90 天前的正常窗口结果，控制表体量
SET GLOBAL event_scheduler = ON;
CREATE EVENT IF NOT EXISTS ev_purge_old_anomaly
ON SCHEDULE EVERY 1 DAY STARTS CONCAT(CURDATE() + INTERVAL 1 DAY, ' 02:00:00')
DO
    DELETE FROM anomaly
     WHERE is_anomaly = 0 AND window_start < NOW() - INTERVAL 90 DAY;
