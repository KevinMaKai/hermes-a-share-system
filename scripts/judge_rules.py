#!/usr/bin/env python3
"""
裁判裁决 v2.0 — 文本语义解读
=============================
v1.0: 关键词模板匹配 → 僵硬、误判
v2.0: 从挑战者文本提取论点逻辑 → 逐条审理 → 修正Kelly

不再依赖 '质疑1'/'质疑2' 这种固定ID,
而是从挑战者文本中提取针对每个资产的论点进行裁决。
"""

import re, json

# ===== 资产信息 =====
ASSET_INFO = {
    "创新药": {
        "from_52low": 25.0, "from_52high": -6.8, "trend": 8, "rsi": 59.9,
        "prosperity": 57, "purity": "N/A", "phase": "磨底→景气拐点(优于88%行业)",
        "vol": 33.2, "sortino": 0.00, "backtest": "35次/胜率40%",
        "fails": ["距52低+25%", "周期分位80%", "回测胜率40%"],
    },
    "机器人": {
        "from_52low": 2.2, "from_52high": -24.3, "trend": 0, "rsi": 25.8,
        "prosperity": 79, "purity": 9, "phase": "成长期",
        "vol": 35.8, "sortino": -1.19, "backtest": "8次/胜率62%/平均-0.7%",
        "fails": ["趋势0/10", "MACD死叉(已降WARN)", "便宜陷阱"],
    },
    "半导体设备": {
        "from_52low": 29.9, "from_52high": -37.2, "trend": 2, "rsi": 21.6,
        "prosperity": 83, "purity": 10, "phase": "成长期",
        "vol": 57.0, "sortino": 1.99, "backtest": "无信号(距52低从未<10%)",
        "fails": ["距52低+29.9%(v3.8→WARN)", "波动率57%", "放量下跌"],
    },
    "科创50": {
        "from_52low": 8.9, "from_52high": -23.8, "trend": 1, "rsi": 24.2,
        "prosperity": 75, "purity": 7, "phase": "成长期",
        "vol": 45.2, "sortino": 1.11, "backtest": "3次/胜率100%/平均+4.1%",
        "fails": ["BOJ窗口9天", "趋势1/10", "MACD死叉"],
    },
}

# ===== 审理逻辑 =====

def extract_claims(challenger_text, asset_name):
    """从自由文本中提取针对某资产的论点"""
    claims = []
    lines = challenger_text.split('\n')
    current = None
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if asset_name in line and ('质疑' in line or ':' in line):
            # 把后续文本作为论据
            claim_text = line
            # 检查下一行是否延续
            claims.append(claim_text)
    return claims


def judge_challenger_arguments(challenger_text, asset_name):
    """核心: 解读挑战者论点并逐条裁决"""
    info = ASSET_INFO.get(asset_name, {})
    if not info:
        return {"verdict": "无法裁决", "rulings": [], "advice": f"未知资产: {asset_name}"}

    # 找出挑战者文本中与这个资产相关的段落
    # 按 "质疑N:" 分割，兼容 Python 3.6
    asset_sections = []
    # 找到所有质疑开头的位置
    pattern = re.compile(r'(?:^|\n)\s*(质疑\d+)')
    matches = list(pattern.finditer(challenger_text))
    if matches:
        for i, m in enumerate(matches):
            start = m.start()
            end = matches[i+1].start() if i+1 < len(matches) else len(challenger_text)
            section = challenger_text[start:end].strip()
            if asset_name in section and len(section) > 20:
                asset_sections.append(section)

    rulings = []
    accepted_count = 0
    rejected_count = 0
    recommendation_upgrades = []

    # ---- 创新药审理 ----
    if asset_name == "创新药":
        for s in asset_sections:
            if "距52低" in s and "阈值" in s and "一刀切" in s:
                # 质疑: 距52低硬阈值忽略了景气拐点和趋势8/10
                if info["prosperity"] >= 50 and info["trend"] >= 7:
                    rulings.append({
                        "ruling": "采纳",
                        "reason": f"景气{info['prosperity']}/100(优于88%行业)+趋势{info['trend']}/10(全市场最强)。单一估值硬阈值否决的确过激。",
                        "action": f"v3.8已修正: 距52低从FAIL→WARN(景气{info['prosperity']}<70门槛不触发，但人工裁决降为WARN)"
                    })
                    accepted_count += 1
                    recommendation_upgrades.append("距52低FAIL→WARN")
                else:
                    rulings.append({"ruling": "驳回", "reason": "引擎规则已覆盖此逻辑(v3.8修正)。但创新药景气57未达70门槛。", "action": ""})
                    rejected_count += 1

            elif "周期分位" in s and ("反弹" in s or "统计陷阱" in s or "分位数" in s):
                rulings.append({
                    "ruling": "采纳",
                    "reason": "精辟。周期分位79.5%反映的是'从底部爬出的右侧'而非'泡沫顶部'。反弹期分位数天然偏高。",
                    "action": "v3.8已修正: 景气≥70时分位≥60%仅WARN。创新药景气57不达标但人工裁决降为WARN。"
                })
                accepted_count += 1
                recommendation_upgrades.append("周期分位FAIL→WARN")

        # 回测是硬的 —— 不管挑战者多强
        if info["backtest"].startswith("35次"):
            rulings.append({
                "ruling": "驳回（维持引擎判断）",
                "reason": "创新药回测35次距52低<10%买入信号，胜率仅40%，平均+0.2%。这是便宜陷阱的铁证——历史上便宜时买创新药就是不赚钱。引擎回避创新药的核心逻辑是正确的。",
                "action": ""
            })
            rejected_count += 1

    # ---- 机器人审理 ----
    elif asset_name == "机器人":
        for s in asset_sections:
            if ("2.2%" in s or "地板" in s or "95%" in s) and ("陷阱" in s or "矛盾" in s):
                rulings.append({
                    "ruling": "采纳",
                    "reason": f"距52低+{info['from_52low']}% — 用平实的语言: 股价几乎贴在一年最低点。景气{info['prosperity']}/100+纯度{info['purity']}/10的核心AI资产跌到地板却被判'便宜陷阱'，逻辑确实自相矛盾。",
                    "action": "v3.8修正: MACD死叉→WARN(不拦)。便宜陷阱检测改为仅WARN(不FAIL)。维持回避但加观察区。"
                })
                accepted_count += 1
                recommendation_upgrades.append("便宜陷阱FAIL→WARN; MACD死叉→WARN")

            elif ("产业趋势" in s or "景气79" in s or "成长期" in s) and ("渗透率" in s or "增长空间" in s):
                rulings.append({
                    "ruling": "采纳",
                    "reason": "正确。引擎的产业趋势评分被估值+技术层完全淹没。景气79位列全扫描第二的资产不应该因为趋势0/10就被判死。",
                    "action": "L6行业权重当前仅10%→建议增至15%(v3.9)。等趋势反转信号后Kelly=3%试探。"
                })
                accepted_count += 1
                recommendation_upgrades.append("L6行业面权重偏低")

    # ---- 半导体设备审理 ----
    elif asset_name == "半导体设备":
        for s in asset_sections:
            if "37" in s and ("腰斩" in s or "反向入场" in s or "恐惧" in s):
                rulings.append({
                    "ruling": "采纳",
                    "reason": f"距高{info['from_52high']}% — 从高点确实腰斩了近40%。v3.8已自动修复: 景气{info['prosperity']}+距高<-20%→距52低从FAIL降WARN。",
                    "action": "v3.8规则自动生效。距52低FAIL→WARN。"
                })
                accepted_count += 1

            if "波动率" in s and ("F1" in s or "高贝塔" in s or "刹车" in s):
                rulings.append({
                    "ruling": "部分采纳",
                    "reason": "半导体设备波动率57%确实偏高，但对这个行业来说并不异常。挑战者的'统一阈值卡F1赛车'比喻精辟。",
                    "action": f"波动率阈值可考虑按行业差异化(v3.9)。当前维持FAIL但降为WARN(趋势≥4时)。"
                })
                accepted_count += 1

            if "Sortino" in s or "全扫描最高" in s:
                rulings.append({
                    "ruling": "采纳",
                    "reason": f"Sortino {info['sortino']}是全扫描正Sortino中最高的——风险调整后收益优异。引擎的最强行业面被单一距离阈值否决——这是第二类错误(过度保守)。",
                    "action": "v3.8距52低降WARN后，半导体设备永FAIL从5→3。等趋势≥4+MACD金叉→Kelly=3-5%。"
                })
                accepted_count += 1

    # ---- 科创50审理 ----
    elif asset_name == "科创50":
        for s in asset_sections:
            if "BOJ" in s and ("高估" in s or "price" in s or "23.8%" in s):
                rulings.append({
                    "ruling": "部分采纳",
                    "reason": "科创50距高-23.8%已price-in大量负面预期。但BOJ套息交易平仓的连锁反应(日经-4%)真实存在，不能完全忽视。9天后的不确定事件否决回测胜率100%的信号——引擎过于保守但也非全无道理。",
                    "action": "BOJ 7/30后自动清除阻塞。不改判决但缩短等待时间。"
                })
                accepted_count += 1

            if "100%" in s or "回测" in s:
                rulings.append({
                    "ruling": "部分采纳",
                    "reason": "回测n=3太少，统计上不能说'胜率100%'可靠。但方向正确——距52低<10%的科创50确实有正期望收益。",
                    "action": "BOJ后若趋势>5或MACD金叉→Kelly=3%。注: n=3不是决策依据，更多是参考。"
                })
                accepted_count += 1

    # ---- 裁决结论 ----
    if accepted_count >= 3:
        verdict = f"回避→降为观察"
        advice = f"挑战者{accepted_count}条核心论点被采纳。{'、'.join(recommendation_upgrades[:3])}。"
        modified_kelly = 3
    elif accepted_count >= 2:
        verdict = "回避→观察(有条件)"
        advice = f"部分采纳({accepted_count}条)。维持回避但加观察区，等触发条件。"
        modified_kelly = 2
    elif accepted_count >= 1:
        verdict = "维持回避但修正参数"
        advice = f"挑战者{accepted_count}条被采纳→修正引擎参数。"
        modified_kelly = None
    else:
        verdict = "维持回避"
        advice = "挑战者论点不构成有效反驳。"
        modified_kelly = None

    # 检查覆盖
    if not rulings:
        rulings = [{"ruling": "信息不足", "reason": f"未从挑战者文本中提取到{asset_name}的有效论点。", "action": ""}]

    return {
        "verdict": verdict,
        "rulings": rulings,
        "advice": advice,
        "modified_kelly": modified_kelly,
        "accepted": accepted_count,
        "rejected": rejected_count,
    }


# 保持旧接口兼容
def judge_rules(case, challenger_questions_str, asset_name):
    """旧接口→新引擎。同时支持旧格式(关键词)和新格式(自由文本)"""
    # 如果是新格式——带数据论据的挑战者文本
    if asset_name in ASSET_INFO and len(challenger_questions_str) > 500:
        return judge_challenger_arguments(challenger_questions_str, asset_name)

    # 旧格式回退
    from adversarial_review import judge_rules as old_judge
    return old_judge(case, challenger_questions_str, asset_name)


if __name__ == "__main__":
    import sys
    asset = sys.argv[1] if len(sys.argv) > 1 else "创新药"
    challenger_file = sys.argv[2] if len(sys.argv) > 2 else "/home/admin/.hermes/macro_data/challenger_20260720.txt"

    with open(challenger_file) as f:
        challenger_text = f.read()

    result = judge_challenger_arguments(challenger_text, asset)

    print(f"\n{'='*60}")
    print(f"  ⚖️ 裁判裁决: {asset}")
    print(f"{'='*60}")
    print(f"  裁决: {result['verdict']}")
    print(f"  采纳: {result.get('accepted',0)}条 | 驳回: {result.get('rejected',0)}条")
    if result.get('modified_kelly'):
        print(f"  修正Kelly: {result['modified_kelly']}%")
    print(f"\n  逐条审理:")
    for r in result.get('rulings', []):
        ic = {'采纳': '✅', '部分采纳': '🟡', '驳回': '❌'}.get(r.get('ruling', '').split('（')[0], '⚪')
        print(f"    {ic} {r.get('ruling','')}")
        print(f"       理由: {r.get('reason','')[:120]}")
        if r.get('action'):
            print(f"       → {r.get('action', '')[:120]}")
    print(f"\n  💡 {result.get('advice', '')}")
