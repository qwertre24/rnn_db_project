<#
一键流程（Windows PowerShell 版，对应 scripts/run_all.sh）
建库 -> 造数 -> 特征 -> 训练三组对比 + 一组消融 -> 推理落库 -> 处置闭环 -> 架构图 -> 索引实验 -> 数字汇总

用法（Windows 自带 PowerShell 5.1 即可）：
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_all.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_all.ps1 -Reset
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_all.ps1 -Reset -AsOf "2026-11-27 17:30"
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_all.ps1 -SkipTrain

说明：
1. -AsOf 冻结数据时间轴；报告里的数字都对应某个固定的 -AsOf，不写则以运行当天为终点。
2. -SkipTrain 表示"复用现有库与模型批次，只重跑推理、处置与报告素材"，
   首次运行或 -Reset 之后不能用（此时库里没有 model_run）。
3. 完整流程约 4 分半，其中训练占 4 分钟。
#>
[CmdletBinding()]
param(
    [switch]$Reset,
    [switch]$SkipTrain,
    [string]$Python = "python",
    [string]$AsOf = ""
)

$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

# 让中文输出在 Windows 控制台不乱码
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

if ($SkipTrain -and $Reset) {
    throw "-SkipTrain 与 -Reset 不能同时使用：重置会删掉模型批次，推理将找不到模型。"
}

$total = if ($SkipTrain) { 5 } else { 12 }
$i = 0
function Step([string]$title, [string[]]$argv) {
    $script:i++
    Write-Host ""
    Write-Host ("[{0}/{1}] {2}" -f $script:i, $total, $title) -ForegroundColor Cyan
    & $Python -X utf8 @argv
    if ($LASTEXITCODE -ne 0) { throw "步骤失败（exit $LASTEXITCODE）：$title" }
}

if ($Reset) {
    Write-Host "[重置] 删除 artifacts\monitor.db（数据全部可再生）" -ForegroundColor Yellow
    foreach ($f in @("artifacts\monitor.db", "artifacts\monitor.db-wal", "artifacts\monitor.db-shm")) {
        if (Test-Path $f) { Remove-Item $f -Force }
    }
}

$t0 = Get-Date

if ($SkipTrain) {
    Write-Host "[跳过] 复用现有 artifacts\monitor.db 与模型批次，只重跑推理、处置与报告素材" -ForegroundColor Yellow
    Write-Host "       首次运行请去掉 -SkipTrain" -ForegroundColor Yellow
} else {
    Step "建表与设备台账"        @("-m", "db.init_db")
    $genArgs = @("-m", "data_gen.generate_logs")
    if ($AsOf) { $genArgs += @("--as-of", $AsOf) }
    Step "生成模拟数据"          $genArgs
    Step "滑窗特征入库"          @("-m", "pipeline.etl")
    Step "训练 LSTM + 时间步均值"        @("-m", "model.train", "--tag", "lstm_mean", "--agg", "mean")
    Step "训练 LSTM + 前 25% 时间步"     @("-m", "model.train", "--tag", "lstm_topk", "--agg", "topk", "--topk", "0.25")
    Step "训练 GRU + 前 25% 时间步"      @("-m", "model.train", "--rnn", "gru", "--tag", "gru_topk", "--agg", "topk", "--topk", "0.25")
    Step "训练消融对照（不排除缓冲期）"   @("-m", "model.train", "--tag", "lstm_mean_nobuf", "--agg", "mean", "--ignore-buffer")
}

Step "推理落库与告警"        @("-m", "model.predict", "--days", "7")
Step "模拟运维处置"          @("-m", "data_gen.simulate_ops")
Step "绘制架构图"            @("-m", "scripts.draw_arch")
Step "索引 EXPLAIN 对照"     @("-m", "scripts.explain_index")
Step "汇总实测数字"          @("-m", "scripts.make_summary")

$cost = ((Get-Date) - $t0).TotalSeconds
Write-Host ""
Write-Host ("完成，总耗时 {0:N0} 秒。启动看板：" -f $cost) -ForegroundColor Green
Write-Host "  $Python -m uvicorn api.app:app --host 127.0.0.1 --port 8000"
Write-Host "  然后浏览器打开 http://127.0.0.1:8000"
Write-Host "接口自测：$Python -m scripts.test_api"
Write-Host "数字来源：artifacts\reports\results_summary.md"
