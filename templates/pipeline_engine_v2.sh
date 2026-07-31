#!/bin/bash
# 引擎扫描脚本 v2 — 超时修复版
# 问题: 1.7G内存机器跑14资产180s不够→exit 124
# 修复: ①去set-e ②宏观+新闻并行 ③360s超时→自动降级5重点标的
OUTDIR="$HOME/.hermes/macro_data"
mkdir -p "$OUTDIR"
DT=$(date +%Y%m%d_%H%M)
cd "$HOME/.hermes/skills/research/a-share-etf-strategy/scripts"

echo "=== Job 1: 引擎扫描 $DT ===" > "$OUTDIR/pipeline_${DT}_01_engine.txt"

# 宏观数据 (后台)
echo "[1/4] 宏观采集..." >> "$OUTDIR/pipeline_${DT}_01_engine.txt"
python3 daily_macro.py > "$OUTDIR/daily_brief_$(date +%Y%m%d).json" 2>/tmp/dm_err.log &
DM_PID=$!

# 全媒体新闻 (后台)
echo "[2/4] 新闻聚合..." >> "$OUTDIR/pipeline_${DT}_01_engine.txt"
python3 news_aggregator.py > "$OUTDIR/news_${DT}.txt" 2>/dev/null &
NEWS_PID=$!

# 等宏观和新闻完成(最长120s)
wait $DM_PID 2>/dev/null || true
wait $NEWS_PID 2>/dev/null || true

# 全资产扫描 (三档输出) — 360s超时，14个资产在这台机器上较慢
echo "[3/4] 引擎全扫描..." >> "$OUTDIR/pipeline_${DT}_01_engine.txt"
timeout 360 python3 -B quant_decision.py > "$OUTDIR/scan_${DT}.txt" 2>/tmp/qd_err.log
SCAN_RC=$?

if [ $SCAN_RC -eq 124 ]; then
    echo "⚠️ 全扫描超时 → 降级: 只扫重点标的" >> "$OUTDIR/pipeline_${DT}_01_engine.txt"
    timeout 240 python3 -B quant_decision.py 科创50 半导体设备 创新药 机器人 恒生科技 > "$OUTDIR/scan_${DT}.txt" 2>/tmp/qd_err.log
fi

# 回测 + 压力测试
echo "[4/4] 回测+压力..." >> "$OUTDIR/pipeline_${DT}_01_engine.txt"
timeout 90 python3 risk_report.py > "$OUTDIR/risk_${DT}.txt" 2>/dev/null || echo "risk: skipped" >> "$OUTDIR/pipeline_${DT}_01_engine.txt"

# 标记完成
echo "DONE $DT" > "$OUTDIR/.pipeline_01_done"
echo "Engine scan complete: $OUTDIR/scan_${DT}.txt"
