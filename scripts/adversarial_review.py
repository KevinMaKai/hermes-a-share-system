#!/usr/bin/env python3
"""
多源异构对抗辩论系统 v1.0
=========================
三Agent架构: 公诉人 → 挑战者 → 裁判

输入: 引擎投资建议
输出: 原始建议 + 修正建议（两份，你对比看）
"""

import json, subprocess, sys
from datetime import datetime

def build_case_file(engine_result, asset_name):
    """把引擎输出转成公诉人案情摘要"""
    tier = engine_result.get('tier', '?')
    checks = engine_result.get('checks', [])
    score = engine_result.get('score', '?')
    kelly = engine_result.get('kelly', 0)
    metrics = engine_result.get('metrics', {})
    
    fails = [(c[0], c[2]) for c in checks if c[1] == 'FAIL']
    warns = [(c[0], c[2]) for c in checks if c[1] == 'WARN']
    passes = len([c for c in checks if c[1] == 'PASS'])
    
    case = f"""=== 公诉人(引擎)案情 ===
资产: {asset_name}
裁决: {tier} | Kelly={kelly}% | {score}

核心数据:
- 现价: {metrics.get('price', '?')}
- 距52高: {metrics.get('fh', '?')}% 距52低: +{metrics.get('fl', '?')}%
- RSI: {metrics.get('rsi', '?')} 趋势: {metrics.get('trend', '?')}/10
- 波动率: {metrics.get('vol', '?')} 景气: {metrics.get('score', '?')}/100
- 周期: {metrics.get('phase', '?')} 纯度: {metrics.get('purity', '?')}

禁止买入的理由({len(fails)}条):
"""
    for name, detail in fails:
        case += f"  ❌ {name}: {detail}\n"
    
    case += f"\n警告信号({len(warns)}条):\n"
    for name, detail in warns[:5]:
        case += f"  ⚠️ {name}: {detail}\n"
    
    case += f"\n通过检查: {passes}项\n"
    case += f"\n公诉人结论: {'建议买入' if tier == '买入' else ('进入观察区,等阻塞解除' if tier == '观察' else '永久回避')}"
    
    return case


def generate_challenger_brief(engine_result, asset_name):
    """生成挑战者辩论方向"""
    tier = engine_result.get('tier', '?')
    fails = [(c[0], c[2]) for c in engine_result.get('checks', []) if c[1] == 'FAIL']
    metrics = engine_result.get('metrics', {})
    
    perspectives = {
        'contrarian': "逆向投资者。质疑任何单一框架的结论。找出公诉人遗漏的风险或机会。",
        'technician': "纯技术派。只看K线/量价/趋势，不相信基本面评分。",
        'macro_bear': "宏观空头。从全球流动性/地缘/利率角度质疑。",
        'value_hunter': "价值投资者。关注商业模式，不看短期价格。",
    }
    
    directions = []
    
    if tier == '回避':
        directions.append(f"{perspectives['contrarian']} 公诉人说回避，要找出'别人恐惧时我贪婪'的可能——资产是否被过度悲观定价？")
        directions.append(f"{perspectives['value_hunter']} 回避=估值贵？但贵不等于没有价值。研究这个资产的长期商业模式。")
    elif tier == '观察':
        directions.append(f"{perspectives['contrarian']} 公诉人说等阻塞解除，要问：阻塞解除后真的会涨？还是更大的风险在等着？")
        directions.append(f"{perspectives['macro_bear']} BOJ/日经是唯一阻塞？还是全球Risk-off的冰山一角？")
    else:
        directions.append(f"{perspectives['contrarian']} 公诉人说买，要找出'别人贪婪时我恐惧'的理由。")
        directions.append(f"{perspectives['technician']} Kelly={engine_result.get('kelly',0)}%仓位建议合理？从技术面看是否有隐忧？")
    
    # Pick the 2 most relevant
    brief = f"""=== 挑战者任务 ===
资产: {asset_name} | 公诉人裁决: {tier}

你从两个对立角度出发，各提出3个质疑：

角度1: {directions[0]}

角度2: {directions[1]}

输出格式:
质疑1: [角度1] 具体质疑
质疑2: [角度1] 具体质疑  
质疑3: [角度1] 具体质疑
质疑4: [角度2] 具体质疑
质疑5: [角度2] 具体质疑
质疑6: [角度2] 具体质疑

每题必须附带数据/逻辑支撑，不能是空洞的"会不会有问题"。"""
    
    return brief


def generate_judge_brief(prosecution_case, challenger_points, asset_name):
    """生成裁判裁决任务"""
    tier = '买入' if '买入' in prosecution_case.split('\n')[2] else ('观察' if '观察' in prosecution_case else '回避')
    
    brief = f"""=== 裁判裁决 ===
资产: {asset_name}

你需要听取双方辩论后做出最终裁决。
你必须明确指出公诉人哪几条判断你同意、哪几条你否决。

公诉人(引擎):
{prosecution_case[:2000]}

挑战者质疑:
{challenger_points[:2000]}

裁决输出格式:
## 裁决: [维持原判/降级/升级]
- 公诉人第X条被挑战者推翻 → 原因
- 挑战者第Y条不被采纳 → 原因
- 修正建议: [具体操作]
- 修正Kelly: [调整后的仓位,0-15%]
- 风险提示: [一句话]
"""
    return brief


def run_adversarial(asset_name, engine_result):
    """主流程: 生成辩论材料 → 等待子Agent辩论 → 输出两份建议"""
    
    case = build_case_file(engine_result, asset_name)
    ch_brief = generate_challenger_brief(engine_result, asset_name)
    
    # Target tier for summary
    tier = engine_result.get('tier', '?')
    kelly = engine_result.get('kelly', 0)
    
    summary = f"""📋 对抗辩论启动: {asset_name}

原始引擎裁决: {tier} | Kelly={kelly}%

后续将启动:
🔴 挑战者(逆向+技术面+宏观空头) → 对原始建议提出6条质疑
⚖️ 裁判(不调LLM/纯规则) → 听取双方→裁决→修正建议

两份建议都会推送给你做对比。"""

    return {
        "case": case,
        "challenger_brief": ch_brief,
        "summary": summary,
        "original_tier": tier,
        "original_kelly": kelly,
    }


def judge_rules(case, challenger_questions_str, asset_name):
    """
    纯规则裁判 — 不调LLM
    在adversarial pipeline里调用
    """
    tier = '回避'
    for line in case.split('\n'):
        if '裁决:' in line:
            if '观察' in line: tier = '观察'
            elif '买入' in line: tier = '买入'
    
    # Parse challenger questions
    questions = [q.strip() for q in challenger_questions_str.split('\n') if q.strip().startswith(('质疑','Q','?'))]
    
    # Rule-based adjudication
    rulings = []
    verdict = '维持原判'
    modified_kelly = None
    advice = ''
    
    # Check if challenger raises valid macro concerns AND asset has temporary blocks
    has_macro_concern = any('BOJ' in q or '日经' in q or 'VIX' in q or '加息' in q or '流动性' in q for q in questions)
    has_valuation_concern = any('估值' in q or '便宜' in q or 'PE' in q or 'PB' in q for q in questions)
    has_tech_concern = any('RSI' in q or 'MACD' in q or '趋势' in q or 'K线' in q for q in questions)
    has_model_concern = any('模型' in q or '参数' in q or '评分' in q or '框架' in q for q in questions)
    has_event_concern = any('政策' in q or '事件' in q or '新闻' in q or '监管' in q for q in questions)
    
    # Rule 1: 如果引擎是回避，挑战者质疑估值/模型 → 考虑降级为观察
    if tier == '回避' and (has_valuation_concern or has_model_concern):
        # Check if most FAILs are temporary
        fails = [l for l in case.split('\n') if '❌' in l]
        temp_fails = [f for f in fails if any(x in f for x in ['BOJ','FOMC','日经','周内','周末'])]
        if len(temp_fails) >= len(fails) * 0.5:
            verdict = '降级:回避→观察'
            rulings.append(f"公诉人的{len(fails)}条FAIL中{len(temp_fails)}条是暂时的({', '.join([f.split(':')[0].strip() for f in temp_fails[:3]])})。挑战者质疑合理。")
            advice = f"降为观察区。等{len(temp_fails)}条暂时阻塞解除后重新评估。"
    
    # Rule 2: 引擎是回避+技术面FAIL但挑战者指出趋势好转 → 维持但缩短等待时间
    if tier == '回避' and has_tech_concern:
        tech_fails = [f for f in fails if any(x in f for x in ['RSI','MACD','趋势','K线','bollinger'])]
        if tech_fails:
            rulings.append(f"公诉人{len(tech_fails)}条技术面FAIL。挑战者如果指出技术面即将反转，但裁判认为需等确认信号。")
            advice = (advice or '') + "维持回避但监控: 若MACD金叉+趋势>5, 一周内重审。"
    
    # Rule 3: 引擎是观察+挑战者有宏观担忧 → 维持观察
    if tier == '观察' and has_macro_concern:
        rulings.append("公诉人已标注BOJ/日经为暂时性阻塞。挑战者宏观担忧与公诉人一致。裁判: 双方共识，维持观察。")
        advice = '维持观察。BOJ 7/30后自动重审。'
    
    # Rule 4: 引擎是买入+挑战者有事件/政策担忧 → 降为观察
    if tier == '买入' and has_event_concern:
        verdict = '降级:买入→观察'
        rulings.append(f"挑战者提出政策/事件风险(公诉人未覆盖)。裁判认为风险确实存在。")
        advice = f'降为观察。确认政策风险解除后执行。'
        modified_kelly = max(0, kelly - 3)
    
    # Rule 5: 挑战者质疑问得多但都不具体 → 维持原判
    if not rulings:
        rulings.append("挑战者质疑不构成有效反驳。公诉人论证逻辑完整。")
        verdict = '维持原判'
        advice = '维持原始建议，无修正。'
    
    if not advice:
        advice = '维持原始建议。'
    
    return {
        'verdict': verdict,
        'rulings': rulings,
        'advice': advice,
        'modified_kelly': modified_kelly,
    }


if __name__ == "__main__":
    # Manual test mode
    print("对抗辩论系统就绪。")
    print("用法: 由引擎调用 build_case_file + generate_challenger_brief")
    print("      → 子Agent执行挑战者辩论")
    print("      → judge_rules() 裁决")
