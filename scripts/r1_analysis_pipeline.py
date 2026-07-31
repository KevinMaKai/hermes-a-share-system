#!/usr/bin/env python3
"""
R1分析流水线
============
V4 Pro 抓数据 → R1 做分析 → 输出最终结论

用法:
  python3 scripts/r1_analysis_pipeline.py 创新药
  python3 scripts/r1_analysis_pipeline.py 全扫描

依赖: DEEPSEEK_API_KEY 环境变量（从 .env 或 config 读取）
"""

import subprocess, sys, json, os, urllib.request

HERMES_HOME = os.path.expanduser("~/.hermes")
SKILL_DIR = os.path.join(HERMES_HOME, "skills/research/a-share-etf-strategy/scripts")
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")

# ============================================================
# Step 1: V4 Pro 抓数据
# ============================================================
def run_data_collection(target="all"):
    """运行所有数据采集脚本"""
    print("=" * 60)
    print("STEP 1: V4 Pro 抓取全球数据...")
    print("=" * 60)
    
    results = {"target": target, "timestamp": __import__('datetime').datetime.now().isoformat()}
    
    # 1a. Daily macro
    try:
        r = subprocess.run(
            ["python3", "daily_macro.py"],
            cwd=SKILL_DIR, capture_output=True, text=True, timeout=120
        )
        results["macro_summary"] = r.stdout[-3000:] if r.stdout else r.stderr[:500]
        print("  ✅ daily_macro.py")
    except Exception as e:
        results["macro_summary"] = f"ERROR: {e}"
        print(f"  ❌ daily_macro.py: {e}")
    
    # 1b. Quant engine
    try:
        r = subprocess.run(
            ["python3", "quant_decision.py", target],
            cwd=SKILL_DIR, capture_output=True, text=True, timeout=180
        )
        results["engine_output"] = r.stdout[-5000:] if r.stdout else r.stderr[:500]
        print(f"  ✅ quant_decision.py {target}")
    except Exception as e:
        results["engine_output"] = f"ERROR: {e}"
        print(f"  ❌ quant_decision.py: {e}")
    
    # 1c. Read latest daily brief
    try:
        brief_path = os.path.join(HERMES_HOME, "macro_data", 
                                   f"daily_brief_{__import__('datetime').datetime.now():%Y%m%d}.json")
        if os.path.exists(brief_path):
            with open(brief_path) as f:
                brief = json.load(f)
            # Extract key parts
            results["wallstreetcn"] = brief.get("wallstreetcn", [])[:5]
            results["events"] = brief.get("events", [])
            results["central_banks"] = brief.get("central_banks", {})
            results["investors"] = {k: v for k, v in brief.get("investors", {}).items() 
                                    if "error" not in str(v)[:50]}
    except: pass
    
    return results


# ============================================================
# Step 2: R1 分析
# ============================================================
def call_r1_for_analysis(data, target):
    """用 DeepSeek R1 模型做投资分析"""
    
    if not DEEPSEEK_API_KEY:
        return "❌ DEEPSEEK_API_KEY 未配置。请在 ~/.hermes/.env 中设置。"
    
    # 构建 prompt — 把所有数据喂给 R1
    system_prompt = """你是A股科技ETF投资首席分析师，融合中信宏观框架和Serenity瓶颈理论。

每次分析必须基于下面提供的数据，不做无依据的判断。输出简洁，敢于说"不买"。

分析框架层级：
1. 宏观风险(VIX/日经/BOJ/FOMC/人民币)
2. 估值位置(距52周高低/周期分位)
3. 技术面(RSI/趋势/K线形态/量价)
4. 行业基本面(景气度/瓶颈纯度/政策)
5. 情绪周期(大盘情绪/周内效应)
6. 引擎综合判决(PASS/FAIL + Kelly仓位)

输出格式（简洁）：
- 一句话结论（买/不买/等 + 原因）
- 3个最关键的利好
- 3个最关键的风险
- 操作建议（代码+金额+条件）"""

    # 精简数据
    engine_out = data.get("engine_output", "无引擎数据")
    macro_out = data.get("macro_summary", "")[:2000]
    events = json.dumps(data.get("events", []), ensure_ascii=False)[:1000]
    wscn = json.dumps(data.get("wallstreetcn", []), ensure_ascii=False)[:1000]
    
    user_prompt = f"""基于以下实时数据，分析 {target} 的投资价值：

=== 量化引擎输出 ===
{engine_out[-4000:]}

=== 宏观简报 ===
{macro_out}

=== 重大事件 ===
{events}

=== 华尔街见闻 ===
{wscn}

请按输出格式给出结论。"""

    # 调用 DeepSeek R1 API
    payload = {
        "model": "deepseek-reasoner",  # R1
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        "max_tokens": 2000,
        "temperature": 0.3,
    }
    
    try:
        url = "https://api.deepseek.com/v1/chat/completions"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode(),
            headers={
                "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
                "Content-Type": "application/json"
            }
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            result = json.loads(resp.read())
        
        reasoning = result["choices"][0]["message"].get("reasoning_content", "")
        content = result["choices"][0]["message"]["content"]
        
        if reasoning:
            return f"[R1 推理过程]\n{reasoning[-1000:]}\n\n[R1 分析结论]\n{content}"
        return content
    except Exception as e:
        return f"❌ R1 API 调用失败: {e}"


# ============================================================
# Main
# ============================================================
if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "all"
    
    # STEP 1: V4 抓数据
    data = run_data_collection(target)
    
    # STEP 2: R1 分析
    print(f"\n{'='*60}")
    print(f"STEP 2: R1 多维度投资分析...")
    print(f"{'='*60}")
    
    analysis = call_r1_for_analysis(data, target)
    print(analysis)
    
    # Save
    output_dir = os.path.join(HERMES_HOME, "macro_data")
    os.makedirs(output_dir, exist_ok=True)
    outfile = os.path.join(output_dir, f"r1_analysis_{target}_{__import__('datetime').datetime.now():%Y%m%d_%H%M%S}.txt")
    with open(outfile, 'w') as f:
        f.write(f"Target: {target}\n")
        f.write(f"Data: {json.dumps({k: str(v)[:200] for k,v in data.items()}, ensure_ascii=False)}\n\n")
        f.write(analysis)
    print(f"\n💾 分析报告已保存: {outfile}")
