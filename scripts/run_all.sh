#!/usr/bin/env bash
# 一键流程：建库 -> 造数 -> 特征 -> 训练三组对比 + 一组消融 -> 推理落库 -> 处置闭环 -> 架构图 -> 索引实验 -> 数字汇总
# 用法：bash scripts/run_all.sh [--reset] [--skip-train] [--as-of "2026-11-27 17:30"]
set -euo pipefail
cd "$(dirname "$0")/.."

PY=${PYTHON:-python3}
RESET=0
SKIP_TRAIN=0
AS_OF=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --reset) RESET=1; shift ;;
    --skip-train) SKIP_TRAIN=1; shift ;;
    --as-of) AS_OF="$2"; shift 2 ;;
    *) shift ;;
  esac
done

if [[ $SKIP_TRAIN -eq 1 && $RESET -eq 1 ]]; then
  echo "错误：--skip-train 与 --reset 不能同时使用（重置会删掉模型批次）" >&2
  exit 1
fi

if [[ $RESET -eq 1 ]]; then
  echo "[重置] 删除 artifacts/monitor.db（数据全部可再生）"
  rm -f artifacts/monitor.db artifacts/monitor.db-wal artifacts/monitor.db-shm
fi

TOTAL=$([[ $SKIP_TRAIN -eq 0 ]] && echo 12 || echo 5)
I=0
step() {
  I=$((I + 1))
  echo "[$I/$TOTAL] $1"
  shift
  "$@"
}

T0=$(date +%s)
if [[ $SKIP_TRAIN -eq 1 ]]; then
  echo "[跳过] 复用现有 artifacts/monitor.db 与模型批次，只重跑推理、处置与报告素材"
else
  GEN_ARGS=(-m data_gen.generate_logs)
  [[ -n "$AS_OF" ]] && GEN_ARGS+=(--as-of "$AS_OF")
  step "建表与设备台账"  $PY -X utf8 -m db.init_db
  step "生成模拟数据"    $PY -X utf8 "${GEN_ARGS[@]}"
  step "滑窗特征入库"    $PY -X utf8 -m pipeline.etl
  step "训练 LSTM + 时间步均值"    $PY -X utf8 -m model.train --tag lstm_mean --agg mean
  step "训练 LSTM + 前 25% 时间步" $PY -X utf8 -m model.train --tag lstm_topk --agg topk --topk 0.25
  step "训练 GRU + 前 25% 时间步"  $PY -X utf8 -m model.train --rnn gru --tag gru_topk --agg topk --topk 0.25
  step "训练消融对照（不排除缓冲期）" $PY -X utf8 -m model.train --tag lstm_mean_nobuf --agg mean --ignore-buffer
fi

step "推理落库与告警"          $PY -X utf8 -m model.predict --days 7
step "模拟运维处置"            $PY -X utf8 -m data_gen.simulate_ops
step "绘制架构图"              $PY -X utf8 -m scripts.draw_arch
step "索引 EXPLAIN 对照"       $PY -X utf8 -m scripts.explain_index
step "汇总实测数字"            $PY -X utf8 -m scripts.make_summary

echo
echo "完成，总耗时 $(( $(date +%s) - T0 )) 秒。启动看板： uvicorn api.app:app --host 0.0.0.0 --port 8000"
echo "数字来源：artifacts/reports/results_summary.md"
