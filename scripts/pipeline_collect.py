#!/usr/bin/env python3
"""
三模分析流水线 — 数据采集脚本 (V4 Pro 负责)
===========================================
每天 14:25 由 Cron Job 1 调用
输出：统一数据 JSON → /home/admin/.hermes/macro_data/

三模分工：
  V4 Pro    → 数据采集（本脚本）+ 行业资金
  R1        → 量化分析 + 多维度推理
  Qwen3-Max → 中国政策 + 行业情绪 + A股特有逻辑
  BlindReview → 盲审挑战（互相找漏洞）
  Validator → 确定性验证（纯规则，不调LLM）
"""

import os, sys, json, subprocess
from datetime import datetime

HERMES_HOME = os.path.expanduser("~/.hermes")
SKILL_DIR = os.path.join(HERMES_HOME, "skills/research/a-share-etf-strategy/scripts")
OUTPUT_DIR = os.path.join(HERMES_HOME, "macro_data")
today = datetime.now().strftime("%Y%m%d")

os.makedirs(OUTPUT_DIR, exist_ok=True)

data_package = {
    "timestamp": datetime.now().isoformat(),
    "date": today,
    "pipeline": "V4→R1→Qwen3-Max",
}

def run(cmd, timeout=180):
    try:
        r = subprocess.run(cmd, shell=True, cwd=SKILL_DIR, 
                           capture_output=True, text=True, timeout=timeout)
        return r.stdout if r.returncode == 0 else f"STDERR: {r.stderr[:500]}"
    except Exception as e:
        return f"ERROR: {e}"

# ============= 0. 全媒体新闻聚合 =============
print("📰 全媒体新闻聚合...")
news_raw = run("python3 news_aggregator.py", timeout=120)
data_package["news_aggregator"] = news_raw[-5000:] if news_raw else "EMPTY"
data_package["pipeline"] = "V4→R1→Qwen→News7源"

# ============= 1. 华尔街见闻 + 宏观经济 =============
print("📰 抓取华尔街见闻 + 宏观...")
macro_raw = run("python3 daily_macro.py", timeout=240)
data_package["macro_raw"] = macro_raw[-8000:] if macro_raw else "EMPTY"

# 2. 全资产扫描
print("📊 全资产量化扫描...")
scan_raw = run("python3 quant_decision.py", timeout=300)
data_package["quant_scan"] = scan_raw[-10000:] if scan_raw else "EMPTY"

# 3. 重点标的分项扫描
targets = ["恒生科技", "机器人", "创新药", "半导体设备", "科创50", "中证500", "创业板"]
for t in targets:
    print(f"🔍 专项扫描: {t}")
    data_package[f"scan_{t}"] = run(f"python3 quant_decision.py {t}", timeout=180)

# 4. 读取 daily_brief JSON（结构化的华尔街见闻快讯）
brief_path = os.path.join(OUTPUT_DIR, f"daily_brief_{today}.json")
if os.path.exists(brief_path):
    try:
        with open(brief_path) as f:
            brief = json.load(f)
        data_package["wallstreetcn_headlines"] = [
            {"source": h.get("source",""), "content": h.get("content","")[:150]}
            for h in brief.get("wallstreetcn", [])[:10]
            if "error" not in h
        ]
        data_package["major_events"] = brief.get("events", [])
        data_package["central_banks"] = brief.get("central_banks", {})
        for k in data_package["central_banks"]:
            if "error" in str(data_package["central_banks"][k]):
                data_package["central_banks"][k] = {"note": "数据不可用"}
    except Exception as e:
        data_package["brief_error"] = str(e)

# 抓取行业主力资金
        flow_raw = run("python3 capital_flow_collector.py", timeout=120)
        data_package["sector_capital_flow"] = flow_raw[-3000:] if flow_raw else "EMPTY"
        print("💰 行业资金采集完成")
        
        # 5. 保存
outfile = os.path.join(OUTPUT_DIR, f"pipeline_data_{today}.json")
with open(outfile, 'w') as f:
    json.dump(data_package, f, indent=2, ensure_ascii=False, default=str)

print(f"\n✅ 数据包已保存: {outfile}")
print(f"   大小: {os.path.getsize(outfile)/1024:.0f}KB")
