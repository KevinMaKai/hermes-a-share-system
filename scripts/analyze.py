#!/usr/bin/env python3
"""
统一投资分析流水线 v1.0
======================
每次分析自动执行: 引擎 → 回测 → 对抗辩论 → 裁判裁决 → 输出双份建议

用法: python3 analyze.py 创新药 科创50 机器人
      python3 analyze.py 创新药          # 单资产深度分析
"""

import sys, json, os, time
from datetime import datetime
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from data_fetcher import yfetch
from quant_decision import Engine, MACRO_SYMS, ASSETS, Tech

def run_engine(asset_name, macro_batch, mkt_sent=55):
    """阶段1: 量化引擎扫描"""
    cfg = ASSETS.get(asset_name)
    if not cfg:
        cfg = {"sym": f"{asset_name}.SS", "type": "?", "region": "?"}
    
    d = yfetch(cfg['sym'])
    if "error" in d:
        return {"error": d['error']}
    
    r = Engine(asset_name, d, macro_batch, mkt_sent=mkt_sent).run()
    return r


def run_backtest(asset_name, engine_result):
    """阶段2: 历史回测 — 便宜时买入的胜率"""
    d = yfetch(ASSETS.get(asset_name, {}).get('sym', f'{asset_name}.SS'))
    if "error" in d:
        return {"error": "数据不足"}
    
    closes = d.get('closes', [])
    if len(closes) < 56:
        return {"error": f"仅{len(closes)}条K线,需≥56条"}
    
    results = []
    for i in range(52, len(closes)-4):
        window = closes[i-52:i+1]
        low_52 = min(window)
        current = window[-1]
        from_low = (current - low_52) / low_52 * 100
        if from_low < 10:
            fwd_ret = (closes[i+4] - closes[i]) / closes[i] * 100
            results.append(fwd_ret)
    
    if not results:
        return {"signal_count": 0, "error": "无符合条件的买入信号(距52低<10%)"}
    
    return {
        "signal_count": len(results),
        "avg_return": round(sum(results)/len(results), 1),
        "win_rate": round(sum(1 for r in results if r>0)/len(results)*100),
        "best": round(max(results), 1),
        "worst": round(min(results), 1),
        "reliable": sum(1 for r in results if r>0)/len(results)*100 > 55,
    }


def run_backtest_grid(asset_name):
    """阶段2B: 多条件组合遍历回测 → 热力表
    
    遍历距52低/趋势/MACD/量比的条件组合，
    输出每个组合的: 信号次数 / 平均4周收益% / 胜率% / 最差% / 可靠?
    表格按胜率降序排列。
    """
    d = yfetch(ASSETS.get(asset_name, {}).get('sym', f'{asset_name}.SS'))
    if "error" in d:
        print(f"  ❌ 数据获取失败: {d['error']}")
        return {"error": d['error']}
    
    closes = d.get('closes', [])
    volumes = d.get('volumes', [])
    
    if len(closes) < 64:
        msg = f"仅{len(closes)}条K线,需≥64条(52+MACD+4周前瞻)"
        print(f"  ❌ {msg}")
        return {"error": msg}
    
    n = len(closes)
    
    # ---- 预计算所有日期的指标 ----
    from_low_arr = [None] * n
    trend_arr = [None] * n
    macd_golden_arr = [None] * n
    vol_ratio_arr = [None] * n
    
    for i in range(52, n):
        window = closes[i - 52:i + 1]
        low_52 = min(window)
        current = window[-1]
        from_low_arr[i] = (current - low_52) / low_52 * 100
    
    for i in range(60, n):
        seg = closes[:i + 1]
        try:
            trend_arr[i] = Tech.trend(seg)
            diff, dea, _ = Tech.macd(seg)
            macd_golden_arr[i] = (diff is not None and dea is not None and diff > dea)
        except Exception:
            trend_arr[i] = 3
            macd_golden_arr[i] = False
    
    has_vol = volumes and len(volumes) >= 21
    for i in range(20, n):
        if has_vol and i < len(volumes):
            avg_vol = sum(volumes[i - 20:i]) / 20
            vol_ratio_arr[i] = volumes[i] / avg_vol if avg_vol > 0 else 1.0
    
    # ---- 条件组合定义 ----
    combos = [
        ("距52低<10%+趋势≥4",
         lambda j: from_low_arr[j] is not None and from_low_arr[j] < 10
                   and trend_arr[j] is not None and trend_arr[j] >= 4),
        ("距52低<10%+MACD金叉",
         lambda j: from_low_arr[j] is not None and from_low_arr[j] < 10
                   and macd_golden_arr[j] is True),
        ("距52低<15%+趋势≥5",
         lambda j: from_low_arr[j] is not None and from_low_arr[j] < 15
                   and trend_arr[j] is not None and trend_arr[j] >= 5),
        ("距52低<10%+趋势≥3+量比<1.5",
         lambda j: from_low_arr[j] is not None and from_low_arr[j] < 10
                   and trend_arr[j] is not None and trend_arr[j] >= 3
                   and vol_ratio_arr[j] is not None and vol_ratio_arr[j] < 1.5),
        ("距52低<5%(基准)",
         lambda j: from_low_arr[j] is not None and from_low_arr[j] < 5),
        ("趋势≥7(动量)",
         lambda j: trend_arr[j] is not None and trend_arr[j] >= 7),
    ]
    
    # ---- 回测 ----
    start = 60  # 需≥60条K线才能算趋势
    results = {}
    for name, condition in combos:
        signals = []
        for i in range(start, n - 4):
            if condition(i):
                fwd_ret = (closes[i + 4] - closes[i]) / closes[i] * 100
                signals.append(fwd_ret)
        
        if signals:
            win_rate = sum(1 for r in signals if r > 0) / len(signals) * 100
            results[name] = {
                "signal_count": len(signals),
                "avg_return": round(sum(signals) / len(signals), 1),
                "win_rate": round(win_rate),
                "worst": round(min(signals), 1),
                "reliable": "✅" if win_rate > 55 else "⚠️",
            }
        else:
            results[name] = {
                "signal_count": 0, "avg_return": 0.0,
                "win_rate": 0, "worst": 0.0, "reliable": "—"
            }
    
    # ---- 输出热力表 ----
    print(f"\n{'='*72}")
    print(f"  🔥 多条件组合回测热力表 — {asset_name}")
    print(f"  📅 数据范围: {len(closes)}条K线 | 起始日需≥60条, 前瞻4周收益")
    print(f"{'='*72}")
    print(f"  {'组合条件':<32} {'信号':>5} {'均收益':>8} {'胜率':>7} {'最差':>8} {'可靠':>5}")
    print(f"  {'-'*68}")
    
    sorted_results = sorted(results.items(), key=lambda x: x[1].get('win_rate', 0), reverse=True)
    for name, r in sorted_results:
        print(f"  {name:<30} {r['signal_count']:>5} {r['avg_return']:>+7.1f}% {r['win_rate']:>6}% {r['worst']:>+7.1f}% {r['reliable']:>4}")
    
    print(f"{'='*72}\n")
    
    return dict(sorted_results)


def run_adversarial(asset_name, engine_result, backtest_result):
    """阶段3: 对抗辩论"""
    from adversarial_review import build_case_file, generate_challenger_brief
    
    case = build_case_file(engine_result, asset_name)
    
    # 回测结果注入公诉人案情
    if backtest_result and backtest_result.get('signal_count', 0) > 0:
        bt_line = (
            f"\n📊 回测数据: 距52低<10%历史买入{backtest_result['signal_count']}次, "
            f"平均4周收益{backtest_result['avg_return']:+.1f}%, "
            f"胜率{backtest_result['win_rate']}%, "
            f"最差{backtest_result['worst']:+.1f}%"
            f"{' → ⚠️ 便宜陷阱' if not backtest_result.get('reliable') else ' → ✅ 可靠信号'}"
        )
        case += bt_line
    
    ch_brief = generate_challenger_brief(engine_result, asset_name)
    
    return {"case": case, "challenger_brief": ch_brief}


def run_judge(asset_name, case, challenger_response):
    """阶段4: 裁判裁决"""
    from judge_rules import judge_rules
    
    result = judge_rules(case, challenger_response, asset_name)
    return result


def format_output(asset_name, engine_result, backtest_result, judge_result):
    """格式化双份建议输出"""
    
    tier_icons = {"买入":"✅","观察":"🟡","回避":"❌"}
    
    out = []
    out.append(f"\n{'═'*50}")
    out.append(f"  📋 原始建议 (引擎 v3.7)")
    out.append(f"{'═'*50}")
    
    icon = tier_icons.get(engine_result.get('tier','?'), '❌')
    out.append(f"  {icon} {asset_name}: {engine_result['tier']}")
    out.append(f"  Kelly: {engine_result.get('kelly',0)}% | {engine_result.get('score','?')}")
    
    if backtest_result and 'signal_count' in backtest_result:
        bt = backtest_result
        if bt.get('error'):
            out.append(f"  📊 回测: {bt['error']}")
        else:
            warn = " ⚠️便宜陷阱" if not bt.get('reliable') else ""
            out.append(f"  📊 回测: {bt['signal_count']}次信号, 平均{bt['avg_return']:+.1f}%, 胜率{bt['win_rate']}%{warn}")
    
    if judge_result:
        out.append(f"\n{'═'*50}")
        out.append(f"  ⚖️ 修正建议 (裁判裁决)")
        out.append(f"{'═'*50}")
        out.append(f"  裁决: {judge_result['verdict']}")
        out.append(f"  采纳: {judge_result.get('accepted',0)}条质疑 | 驳回: {judge_result.get('rejected',0)}条")
        mk = judge_result.get('modified_kelly')
        if mk is not None:
            out.append(f"  修正Kelly: {mk}%")
        out.append(f"  💡 {judge_result.get('advice','')}")
        
        out.append(f"\n  逐条审理:")
        for r in judge_result.get('rulings', []):
            ic = {'采纳':'✅','部分采纳':'🟡','驳回':'❌'}.get(r.get('ruling',''), '⚪')
            out.append(f"    {ic} {r['id']}: {r['ruling']}")
            if r.get('action'):
                out.append(f"       → {r['action'][:100]}")
    
    return '\n'.join(out)


def analyze(assets, challenger_text=None):
    """
    主入口: 对指定资产进行完整分析流程
    
    如果有challenger_text(来自子Agent的辩论),就执行裁判裁决
    如果没有,只输出引擎+回测结果,等待挑战者辩论后再裁决
    """
    print(f"╔{'═'*58}╗")
    print(f"║  统一投资分析流水线 — 引擎→回测→对抗辩论→裁决{'  ║'}")
    print(f"║  时间: {datetime.now():%Y-%m-%d %H:%M}{' '*35}║")
    print(f"╚{'═'*58}╝")
    
    # Fetch macro
    print("\n⏳ 抓取宏观数据...")
    macro_batch = {k: yfetch(v, "3mo") for k, v in MACRO_SYMS.items()}
    
    results = {}
    for asset_name in assets:
        if not asset_name or asset_name == 'all':
            continue
        
        print(f"\n{'─'*60}")
        print(f"  🔍 分析: {asset_name}")
        print(f"{'─'*60}")
        
        # 1. Engine
        engine_result = run_engine(asset_name, macro_batch)
        if 'error' in engine_result:
            print(f"  ❌ 引擎错误: {engine_result['error'][:80]}")
            results[asset_name] = {"error": engine_result['error']}
            continue
        
        # 2. Backtest
        backtest_result = run_backtest(asset_name, engine_result)
        
        # 3. Adversarial — generate case + brief
        adv = run_adversarial(asset_name, engine_result, backtest_result)
        
        # 4. Judge — if challenger text provided
        judge_result = None
        if challenger_text:
            judge_result = run_judge(asset_name, adv['case'], challenger_text)
        
        # Output
        output = format_output(asset_name, engine_result, backtest_result, judge_result)
        print(output)
        
        results[asset_name] = {
            'engine': engine_result,
            'backtest': backtest_result,
            'case': adv['case'],
            'challenger_brief': adv['challenger_brief'],
            'judge': judge_result,
        }
    
    return results


if __name__ == "__main__":
    assets = sys.argv[1:] if len(sys.argv) > 1 else ['科创50']
    # "全资产" / "all" → 展开为所有资产
    if assets == ['全资产'] or assets == ['all']:
        assets = list(ASSETS.keys())
    analyze(assets)
