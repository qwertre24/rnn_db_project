# 机房设备日志异常检测系统（RNN + 数据库参考实现）

配套《数据库应用设计》《神经网络》联合大作业的教师参考实现。完整链路：**模拟数据生成 → 落库 → 滑窗特征工程 → LSTM 自编码器训练 → 重构误差回写 → 触发器自动告警 → 运维处置闭环 → FastAPI 接口与看板**。

学生版可删掉 `model/`、`api/`、`web/` 作为半成品骨架；教师演示可直接跑通全流程。

---

## 一、环境

| 组件 | 版本 | 说明 |
|---|---|---|
| Python | 3.10+（已在 3.12.11 验证；3.8.5 也已兼容，见下方"环境差异"） | |
| torch | 2.15.0+cpu | CPU 足够，单次训练 40 epoch 约 1 分钟 |
| pandas / numpy / scikit-learn | 2.2.3 / 1.26.4 / 1.4.0 | |
| fastapi / uvicorn | 0.116.0 / 0.40.0 | 接口层 |
| matplotlib | 3.11.0 | 训练曲线与评估图 |
| SQLite | Python 内置 | 默认库，零安装 |

```bash
pip install -r requirements.txt
# torch 建议走官方 CPU 源，避免拉巨大的 CUDA 包
pip install torch --index-url https://download.pytorch.org/whl/cpu
```

### 环境差异（Windows + Anaconda Python 3.8）

本仓库同样支持 Python 3.8（本机 Anaconda base 即是）：

- 代码避免 3.9+ 运行时语法，例如 `dict | dict` 已改写为 `{**a, **b}`（`model/train.py`）；
- `api/app.py` 里的 `list[dict]`、`str | None` 注解在 3.8 上由 `eval_type_backport` 负责解析，接口代码无需改写；
- `requirements.txt` 用环境标记（`python_version`）分别给出 3.9+ 与 3.8 两套版本，直接安装即可；
- 3.8 + torch 2.4.1 实测 F1 约 0.71（3.12 参考值为 0.76），差异来自 torch/numpy 版本与随机初始化，流程本身无差别。

## 二、四步跑通

```bash
cd rnn-db-project

python -m db.init_db                 # 建表 + 6 台设备台账 + 自检
python -m data_gen.generate_logs     # 生成 25062 条读数、4244 条日志（约 5 秒）
python -m pipeline.etl               # 12 点滑窗 → 24996 行特征表（约 8 秒）
python -m model.train --tag lstm_mean --agg mean   # 训练（40 epoch，约 50 秒）
python -m model.train --tag lstm_topk --agg topk --topk 0.25          # 对比实验：聚合方式
python -m model.train --rnn gru --tag gru_topk --agg topk --topk 0.25 # 对比实验：GRU
python -m model.train --tag lstm_mean_nobuf --agg mean --ignore-buffer # 消融：不排除缓冲期
python -m model.predict --days 7     # 推理 6042 个窗口并落库，触发器自动生成告警
python -m data_gen.simulate_ops      # 模拟运维处置，形成告警闭环
python -m scripts.explain_index      # 索引前后 EXPLAIN + 耗时对照（可选，报告用）
python -m scripts.make_summary       # 汇总全部数字到 results_summary.md（可选）
uvicorn api.app:app --host 0.0.0.0 --port 8000     # 打开 http://localhost:8000
```

也可以一条命令跑完前六步：

```bash
bash scripts/run_all.sh
```

Windows 上没有 bash，用同功能的 PowerShell 版（系统自带 PowerShell 5.1 即可）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_all.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_all.ps1 -Reset      # 先删库重来
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_all.ps1 -SkipTrain  # 复用现有库与模型，只重跑推理与报告素材（首次不能用）
```

> 重置环境：删除 `artifacts/monitor.db` 后重新执行 `db.init_db` 即可，数据全部可再生（随机种子固定为 `20261116`）。

## 三、目录结构

```
rnn-db-project/
├── config.py                 全局参数（设备数、窗口长度、超参、阈值分位）
├── db/
│   ├── schema_sqlite.sql     8 表 + 3 视图 + 3 触发器（开箱可用）
│   ├── schema_mysql.sql      MySQL 8.0 版，另含存储过程、函数、事件
│   ├── db.py                 SQLite/MySQL 统一访问层（事务、批量、占位符差异）
│   └── init_db.py            建库 + 设备台账 + 自检
├── data_gen/
│   ├── generate_logs.py      5 类故障注入，保证测试段覆盖全部类型
│   └── simulate_ops.py       模拟运维处置历史告警
├── pipeline/
│   ├── etl.py                滑窗统计特征入库（含趋势斜率、缓冲期标记）
│   ├── dataset.py            序列样本构造、时间切分
│   └── viz.py                评估图
├── model/
│   ├── model.py              LSTM/GRU 自编码器 + 异常分聚合
│   ├── train.py              只用干净正常样本训练，校准集定阈值
│   └── predict.py            推理落库，自动选 F1 最高批次
├── api/app.py                FastAPI 接口（含告警接单、处置闭环）
├── web/index.html            单页运维看板（Chart.js 本地化，可离线）
├── scripts/
│   ├── run_all.sh            一键流程（bash）
│   ├── run_all.ps1           一键流程（Windows PowerShell，3.8 环境用这个）
│   ├── test_api.py           12 项接口自测
│   ├── make_snapshot.py      生成离线快照（无服务也能截图）
│   ├── explain_index.py      索引前后 EXPLAIN + 耗时对照实验
│   ├── make_summary.py       从库现算全部数字 → results_summary.md
│   ├── draw_arch.py          系统架构图
│   ├── build_taskbook.py     任务书 Word
│   ├── build_rubric.py       评分标准 Excel
│   └── build_report_template.py  报告模板 Word
├── docs/                     数据字典、部署说明
└── artifacts/                数据库、CSV 留档、模型、图表（可再生）
```

## 四、参考结果

> 以下数字全部由 `python -m scripts.make_summary` 从当前数据库现算，写入
> `artifacts/reports/results_summary.md`。**报告正文请只引用该文件**，不要手工抄数字。

数据：6 台设备 × 30 天 × 10 分钟，25062 条读数，4244 条日志，故障点 1310 个（5.23%）；特征窗口 24996 行，序列样本 24786 个（`36 × 14`）；按时间切分：训练段 19830 条、测试段 4956 条（其中故障 529）。

| 模型与聚合 | 参数量 | 精确率 | 召回率 | F1 | AUC |
|---|---|---|---|---|---|
| GRU + 前 25% 时间步均值（**线上生效**） | 10398 | 0.740 | 0.898 | **0.811** | 0.978 |
| LSTM + 前 25% 时间步均值 | 13534 | 0.844 | 0.716 | 0.775 | 0.965 |
| LSTM + 时间步均值 | 13534 | 0.785 | 0.730 | 0.756 | 0.964 |
| LSTM + 时间步均值（**消融：不排除缓冲期**） | 13534 | 0.516 | 0.522 | 0.519 | 0.922 |

按故障类型召回（GRU+topk）：散热异常温升 0.956、网络断流 0.896、内存泄漏 0.885、CPU 突升 0.880、磁盘 IO 阻塞 0.826。

告警：6054 个推理窗口（最近 7 天）中判定 913 个异常；若逐窗建告警会生成 913 条，经触发器 60 分钟抑制后为 165 条（约 23.6 条/天）；模拟处置后 closed 143 条、ack 6 条、pending 16 条，误报 26 条（18.2%，与模型评估同口径），另有 37 条落在故障恢复期，属于"告警偏晚"而非误报。

> 以上为**冻结时间轴** `-AsOf "2026-11-27 17:30"` 的结果，任何人按 README 重跑都会得到同一组数字。
> 不指定 `-AsOf` 时数据以运行当天为终点，指标会有小幅波动（实测同一命令仅时间轴平移 10 分钟，
> LSTM+mean 的 F1 就从 0.726 变到 0.756，所以报告数字必须冻结时间轴）。

![看板](报告/figures/dashboard.png)

![架构](报告/figures/architecture.png)

## 五、三个值得让学生自己踩的坑

1. **标签滞后**：特征窗口覆盖过去 2 小时，故障刚结束时特征里仍有残留，这些样本既污染训练又被算作误报。加 `near_fault` 缓冲期标记后，同模型同数据下 F1 从 0.519 提升到 0.756（`python -m model.train --tag xxx --ignore-buffer` 可复现消融）。学生若不做这一步，常见结论是"模型不行"。
2. **告警刷屏**：一个持续 4 小时的故障会产生二十多个异常窗口，7 天数据逐窗建告警是 913 条。触发器里按"同设备 60 分钟内已有未闭环告警则抑制"压缩到 165 条（约 23.6 条/天）。
3. **外键删除语义**：清理旧批次时，`maintenance_record.alert_id` 必须是 `ON DELETE SET NULL`（历史事实不能跟着告警消失），否则报 `FOREIGN KEY constraint failed`。

## 六、常见问题

**训练很慢 / 卡住**：确认装的是 CPU 版 torch；`config.py` 里 `EPOCHS` 可降到 10 先验证流程。

**指标和 README 里的数字对不上**：先跑 `python -m scripts.make_summary` 看当前库的真实数字。数据时间轴以运行当天为终点，周末分布随日期平移，换一天重跑指标会有小幅波动；另外 pandas/torch 版本不同也会带来差异，比对时以同一台机器、同一次运行为准。

**没装 chromium 也要看板截图**：`python -m scripts.make_snapshot` 会生成 `web/snapshot.html`（数据内联，双击即可看），再用浏览器打开截图。

**端口被占用**：`uvicorn api.app:app --port 8001`，看板顶部接口地址在 `web/index.html` 里改。

**`python -m scripts.xxx` 报 No module named 'scripts.xxx'**：环境里已装了同名 `scripts` 包（Anaconda 自带）会抢占命名空间包。本项目已加 `scripts/__init__.py`，常规包优先于 site-packages，无需再处理。

**生成交付物（任务书/评分标准/报告模板）报 PermissionError**：这三个脚本默认写到仓库外三级的 `交付/` 目录（原教师包布局）。单独 clone 时该路径不可写，现已自动回退到项目内的 `交付/`。

**想换 MySQL**：见 `docs/部署说明.md`，只需设置 `DB_TYPE=mysql` 与连接参数，代码不用改。

## 七、许可与用途

仅用于课程教学。模拟数据由随机种子生成，不含任何真实设备信息。
