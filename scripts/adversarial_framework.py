#!/usr/bin/env python3
"""
多源异构对抗分析框架 v1.0
==========================
基于 Google Agentic Design Patterns (Antonio Gulli, 2025) 的:
  Pattern 5: Multi-Agent Debate (advocate / skeptic / synthesizer)
  Pattern 6: Verifier-Critic (generator → critic → revise)
  Pattern 2: Reflexion (self-correction)

映射到投资分析:
  Advocate(多头)  = 收集所有看涨信号(技术/资金/宏观/周期/历史类比)
  Skeptic(空头)   = 收集所有看跌信号(同源异构)
  Judge(裁判)     = 多空对冲→综合判决→周期过滤→最终结论

核心原则: 不是让LLM互吵, 而是让异构数据源从不同角度各自独立判决,
         然后对抗碰撞。数据驱动, 不是观点驱动。

使用:
  python3 adversarial_framework.py 黄金
  python3 adversarial_framework.py 半导体设备
"""

import urllib.request, json, math, sys
from datetime import datetime
from collections import OrderedDict

# 引入引擎组件
from data_fetcher import yfetch
from quant_decision import Macro, Tech, EconomicCycle, ASSETS, IND, MACRO_SYMS, rets, avg, sd

# ===== 黄金/商品特殊配置 =====
COMMODITY_SYMS = {
    "黄金": {"sym": "GC=F", "type": "商品", "region": "全球"},
    "原油": {"sym": "CL=F", "type": "商品", "region": "全球"},
    "铜":   {"sym": "HG=F", "type": "商品", "region": "全球"},
    "白银": {"sym": "SI=F", "type": "商品", "region": "全球"},
}

# 黄金特殊: 额外加入gold-api.com现货
def fetch_gold_spot():
    """从gold-api.com获取实时现货黄金"""
    try:
        url = "https://api.gold-api.com/price/XAU"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            d = json.loads(resp.read())
        return d.get("price")
    except:
        return None


# ===== 信号源定义 =====
class SignalSources:
    """六源异构信号采集 — 每个源独立判断, 互不知道彼此结论"""

    @staticmethod
    def source_technical(closes, highs, lows, volumes):
        """源1: 技术面 (RSI/MACD/趋势/布林)"""
        signals = {"bull": [], "bear": [], "neutral": []}
        if len(closes) < 60:
            signals["neutral"].append("数据不足")
            return signals

        rsi = Tech.rsi(closes)
        trend = Tech.trend(closes)
        mdiff, mdea, mbar = Tech.macd(closes)
        bu, bl, bw, pb = Tech.bollinger(closes)

        # RSI
        if rsi is not None:
            if rsi < 30:
                signals["bull"].append(f"RSI={rsi}极度超卖→反弹概率高")
            elif rsi < 40:
                signals["bull"].append(f"RSI={rsi}超卖区域")
            elif rsi > 70:
                signals["bear"].append(f"RSI={rsi}超买→回调风险")
            elif rsi > 60:
                signals["bear"].append(f"RSI={rsi}偏高")
            else:
                signals["neutral"].append(f"RSI={rsi}中性")

        # 趋势
        if trend >= 7:
            signals["bull"].append(f"趋势{trend}/10→强势")
        elif trend <= 3:
            signals["bear"].append(f"趋势{trend}/10→弱势")
        else:
            signals["neutral"].append(f"趋势{trend}/10中性")

        # MACD
        if mdiff is not None and mdea is not None:
            if mdiff > mdea and mdiff > 0:
                signals["bull"].append("MACD金叉+零轴上")
            elif mdiff > mdea:
                signals["bull"].append("MACD金叉+零轴下(反弹信号)")
            elif mdiff < mdea and mdiff < 0:
                signals["bear"].append("MACD死叉+零轴下")
            else:
                signals["bear"].append("MACD死叉")

        # 布林
        if pb is not None:
            if pb < 0.2:
                signals["bull"].append(f"触及布林下轨(%B={pb}%)")
            elif pb > 0.8:
                signals["bear"].append(f"触及布林上轨(%B={pb}%)")

        return signals

    @staticmethod
    def source_valuation(price, high52, low52, name, macro_batch):
        """源2: 估值/位置 (距高低/分位)"""
        signals = {"bull": [], "bear": [], "neutral": []}
        if not all([price, high52, low52]):
            signals["neutral"].append("无52周数据")
            return signals

        fl = (price - low52) / low52 * 100  # 距低
        fh = (price - high52) / high52 * 100  # 距高

        if fl <= 5:
            signals["bull"].append(f"距52低仅+{fl:.1f}%→地板价")
        elif fl <= 15:
            signals["bull"].append(f"距52低+{fl:.1f}%→低位")
        elif fl > 30:
            signals["bear"].append(f"距52低+{fl:.1f}%→高位")

        if fh < -30:
            signals["bull"].append(f"距52高{fh:.0f}%→从高点大幅回撤")
        elif fh > -5:
            signals["bear"].append(f"距52高{fh:.0f}%→接近高点")

        return signals

    @staticmethod
    def source_macro_cycle(name, macro_batch):
        """源3: 经济周期 (EconomicCycle四象限)"""
        signals = {"bull": [], "bear": [], "neutral": []}
        cycle = EconomicCycle.determine(macro_batch)
        fit = EconomicCycle.asset_fit(name, cycle["name"])

        signals["cycle"] = cycle["name"]
        if fit == 2:
            signals["bull"].append(f"{cycle['name']}→{name}强匹配(周期顺风)")
        elif fit == 0:
            signals["bear"].append(f"{cycle['name']}→{name}不匹配(周期逆风)")
        else:
            signals["neutral"].append(f"{cycle['name']}→{name}中性")

        # 增长/通胀细分
        if cycle["growth"] == "up":
            signals["bull"].append("全球增长上行")
        else:
            signals["bear"].append("全球增长下行")

        if cycle["inflation"] == "up":
            signals["bear"].append("通胀上行→实际利率高")
        else:
            signals["bull"].append("通胀下行→实际利率低")

        return signals

    @staticmethod
    def source_cross_asset(name, macro_batch):
        """源4: 跨资产信号 (DXY/收益率/铜金比/油金比对黄金的交叉影响)"""
        signals = {"bull": [], "bear": [], "neutral": []}

        # DXY → 黄金反向
        dxy_c = macro_batch.get("DXY", {}).get("closes", [])
        if dxy_c:
            dxy_now = dxy_c[-1]
            if dxy_now < 99:
                signals["bull"].append(f"美元弱(DXY={dxy_now:.1f})→利好黄金")
            elif dxy_now > 103:
                signals["bear"].append(f"美元强(DXY={dxy_now:.1f})→压制黄金")
            else:
                signals["neutral"].append(f"美元中性(DXY={dxy_now:.1f})")

        # 美10Y → 黄金成本
        y10 = macro_batch.get("US10Y", {}).get("price")
        if y10:
            if y10 > 4.5:
                signals["bear"].append(f"美10Y={y10:.1f}%→高实际利率压制黄金")
            elif y10 < 3.5:
                signals["bull"].append(f"美10Y={y10:.1f}%→低利率利好黄金")
            else:
                signals["neutral"].append(f"美10Y={y10:.1f}%中性")

        # VIX → 避险需求
        vix = macro_batch.get("VIX", {}).get("price")
        vix_c = macro_batch.get("VIX", {}).get("closes", [])
        if vix_c and len(vix_c) >= 2:
            vix_chg = (vix_c[-1] / vix_c[-2] - 1) * 100
            if vix and vix > 25:
                signals["bull"].append(f"VIX={vix:.0f}恐慌→避险买盘")
            elif vix and vix < 13:
                signals["bear"].append(f"VIX={vix:.0f}乐观→避险需求低")
            else:
                signals["neutral"].append(f"VIX={vix:.0f}正常")

        # 铜/金比 → 工业需求 vs 避险
        cu = macro_batch.get("铜", {}).get("price")
        au = macro_batch.get("黄金", {}).get("price")
        if cu and au:
            cg = cu / au
            if cg < 0.00014:
                signals["bull"].append("铜金比极低→经济弱,避险需求高")
            elif cg > 0.00020:
                signals["bear"].append("铜金比高→经济强,风险偏好高,黄金弱")

        # 原油 → 通胀预期
        oil_c = macro_batch.get("原油", {}).get("closes", [])
        if oil_c and len(oil_c) >= 5:
            oil_now = oil_c[-1]
            oil_5d = (oil_c[-1] / oil_c[-5] - 1) * 100
            if oil_now > 85 and oil_5d > 3:
                signals["bull"].append("油价飙升→通胀预期升→黄金对冲需求")
            elif oil_now < 65 and oil_5d < -3:
                signals["neutral"].append("油价下跌→通缩预期→黄金无通胀对冲需求")

        return signals

    @staticmethod
    def source_risk_metrics(closes):
        """源5: 风险量化 (波动率/Sortino/回撤/VaR)"""
        signals = {"bull": [], "bear": [], "neutral": []}
        r = rets(closes)
        if len(r) < 20:
            signals["neutral"].append("数据不足")
            return signals

        vol = sd(r) * math.sqrt(252)
        ar = avg(r) * 252
        rf = 0.025 / 252
        ds = [min(0, x - rf) ** 2 for x in r]
        ds_std = math.sqrt(sum(ds) / len(ds)) * math.sqrt(252) if ds else 0
        sortino = (ar - 0.025) / ds_std if ds_std > 0 else None

        # 最大回撤
        peak = closes[0]; dd = 0
        for p in closes:
            if p > peak: peak = p
            d = (peak - p) / peak
            if d > dd: dd = d

        if vol > 0.50:
            signals["bear"].append(f"年化波动率{vol*100:.0f}%→极端不稳定")
        elif vol < 0.15:
            signals["bull"].append(f"年化波动率{vol*100:.0f}%→稳定")
        else:
            signals["neutral"].append(f"波动率{vol*100:.0f}%正常")

        if sortino is not None:
            if sortino > 1.0:
                signals["bull"].append(f"Sortino={sortino:.2f}→风险调整优秀")
            elif sortino < 0:
                signals["bear"].append(f"Sortino={sortino:.2f}→下行风险大")
            else:
                signals["neutral"].append(f"Sortino={sortino:.2f}一般")

        if dd > 0.40:
            signals["bear"].append(f"最大回撤{dd*100:.0f}%→历史风险高")

        return signals

    @staticmethod
    def source_historical_analog(name, closes, macro_batch):
        """源6: 历史类比 (当前技术形态 vs 历史相似期)"""
        signals = {"bull": [], "bear": [], "neutral": []}
        if len(closes) < 60:
            signals["neutral"].append("数据不足")
            return signals

        # 计算20日动量
        mom_20 = (closes[-1] / closes[-20] - 1) * 100
        # RSI
        rsi = Tech.rsi(closes)
        # 距低
        low52 = min(closes[-252:] if len(closes) >= 252 else closes)
        fl = (closes[-1] / low52 - 1) * 100

        # 历史类比规则库
        if rsi and rsi < 25 and mom_20 < -10:
            signals["bull"].append(
                f"历史类比: RSI={rsi}+20日跌{mom_20:.0f}%→"
                f"类似2018Q4/2022Q3极度恐慌后反弹概率70%+"
            )
        elif rsi and rsi > 75 and mom_20 > 15:
            signals["bear"].append(
                f"历史类比: RSI={rsi}+20日涨{mom_20:.0f}%→"
                f"类似2021Q1/2024Q4顶部信号"
            )
        elif fl < 5 and rsi and rsi < 35:
            signals["bull"].append(
                f"历史类比: 地板+超卖→"
                f"类似2019Q1/2023Q1黄金坑形态"
            )
        else:
            signals["neutral"].append(
                f"无明确历史类比(20日{mom_20:+.0f}%, RSI={rsi})"
            )

        return signals


# ===== 对抗辩论 =====
class AdversarialDebate:
    """多空对抗 + 裁判综合"""

    @staticmethod
    def debate(name, all_sources, cycle_info):
        """
        Pattern 5: Multi-Agent Debate
        Advocate(多头) vs Skeptic(空头) → Judge(裁判)
        """
        bull_points = []
        bear_points = []
        neutral_points = []

        for source_name, signals in all_sources.items():
            for pt in signals.get("bull", []):
                bull_points.append(f"[{source_name}] {pt}")
            for pt in signals.get("bear", []):
                bear_points.append(f"[{source_name}] {pt}")
            for pt in signals.get("neutral", []):
                neutral_points.append(f"[{source_name}] {pt}")

        # ===== Judge: 量化裁判 =====
        bull_score = len(bull_points)
        bear_score = len(bear_points)
        total = bull_score + bear_score + len(neutral_points)

        if total == 0:
            verdict = "无信号"
            confidence = 0
        else:
            # 多空比 (0-100, 50=中性)
            ratio = bull_score / max(bull_score + bear_score, 1) * 100
            confidence = abs(ratio - 50) * 2  # 0-100

            # 周期过滤: 如果周期fit=0, 多头扣分
            cycle_fit = cycle_info.get("fit", 1)
            if cycle_fit == 0:
                ratio = max(0, ratio - 15)  # 周期逆风→多头扣15分
                verdict_note = f" (周期逆风-15)"
            elif cycle_fit == 2:
                ratio = min(100, ratio + 10)  # 周期顺风+10
                verdict_note = f" (周期顺风+10)"
            else:
                verdict_note = ""

            if ratio >= 65:
                verdict = f"🟢 看多 ({ratio:.0f}%多){verdict_note}"
            elif ratio >= 55:
                verdict = f"🟢 偏多 ({ratio:.0f}%多){verdict_note}"
            elif ratio <= 35:
                verdict = f"🔴 看空 ({100-ratio:.0f}%空){verdict_note}"
            elif ratio <= 45:
                verdict = f"🔴 偏空 ({100-ratio:.0f}%空){verdict_note}"
            else:
                verdict = f"🟡 中性 ({ratio:.0f}%多){verdict_note}"

        return {
            "verdict": verdict,
            "bull_points": bull_points,
            "bear_points": bear_points,
            "neutral_points": neutral_points,
            "bull_score": bull_score,
            "bear_score": bear_score,
            "confidence": round(confidence, 0),
        }


# ===== 主流程 =====
def analyze(name, macro_batch=None):
    """对单个资产运行多源异构对抗分析"""

    # 获取数据
    if name in COMMODITY_SYMS:
        sym = COMMODITY_SYMS[name]["sym"]
        asset_data = yfetch(sym)
        asset_type = "商品"
    elif name in ASSETS:
        sym = ASSETS[name]["sym"]
        asset_data = yfetch(sym)
        asset_type = ASSETS[name].get("type", "?")
    else:
        return {"error": f"未知资产: {name}"}

    if "error" in asset_data or not asset_data.get("closes"):
        return {"error": f"数据获取失败: {asset_data.get('error', '?')}"}

    closes = asset_data["closes"]
    highs = asset_data.get("highs", [])
    lows = asset_data.get("lows", [])
    volumes = asset_data.get("volumes", [])
    price = asset_data.get("price", closes[-1] if closes else None)

    # 获取宏观数据
    if macro_batch is None:
        print("⏳ 抓取宏观数据...")
        macro_batch = {k: yfetch(v, "3mo") for k, v in MACRO_SYMS.items()}

    # 经济周期
    cycle = EconomicCycle.determine(macro_batch)
    cycle_fit = EconomicCycle.asset_fit(name, cycle["name"])

    # ===== 六源异构信号采集 =====
    sources = {
        "技术面": SignalSources.source_technical(closes, highs, lows, volumes),
        "估值面": SignalSources.source_valuation(
            price, asset_data.get("52H"), asset_data.get("52L"), name, macro_batch
        ),
        "经济周期": SignalSources.source_macro_cycle(name, macro_batch),
        "跨资产": SignalSources.source_cross_asset(name, macro_batch),
        "风险量化": SignalSources.source_risk_metrics(closes),
        "历史类比": SignalSources.source_historical_analog(name, closes, macro_batch),
    }

    # ===== 对抗辩论 =====
    cycle_info = {"name": cycle["name"], "fit": cycle_fit,
                  "growth": cycle["growth"], "inflation": cycle["inflation"]}
    debate_result = AdversarialDebate.debate(name, sources, cycle_info)

    return {
        "asset": name,
        "type": asset_type,
        "price": price,
        "cycle": cycle,
        "cycle_fit": cycle_fit,
        "sources": sources,
        "debate": debate_result,
    }


def print_report(result):
    """打印对抗分析报告"""
    if "error" in result:
        print(f"❌ {result['error']}")
        return

    name = result["asset"]
    cycle = result["cycle"]
    debate = result["debate"]

    print(f"\n{'='*70}")
    print(f"  🔬 多源异构对抗分析: {name} ({result['type']})")
    print(f"  {datetime.now():%Y-%m-%d %H:%M} | 现价: {result['price']}")
    print(f"{'='*70}")

    # 经济周期
    print(f"\n  🔄 经济周期: {cycle['emoji']} {cycle['name']}")
    print(f"     增长:{'↑' if cycle['growth']=='up' else '↓'}(score={cycle['growth_score']:+d}) "
          f"通胀:{'↑' if cycle['inflation']=='up' else '↓'}(score={cycle['infl_score']:+d})")

    # 多空对抗
    print(f"\n  📊 多空对抗:")
    print(f"     多头信号({debate['bull_score']}条):")
    for pt in debate["bull_points"]:
        print(f"       🟢 {pt}")
    if not debate["bull_points"]:
        print(f"       (无)")

    print(f"\n     空头信号({debate['bear_score']}条):")
    for pt in debate["bear_points"]:
        print(f"       🔴 {pt}")
    if not debate["bear_points"]:
        print(f"       (无)")

    if debate["neutral_points"]:
        print(f"\n     中性信号({len(debate['neutral_points'])}条):")
        for pt in debate["neutral_points"][:3]:
            print(f"       ⚪ {pt}")
        if len(debate["neutral_points"]) > 3:
            print(f"       ...还有{len(debate['neutral_points'])-3}条")

    # 判决
    print(f"\n{'='*70}")
    print(f"  ⚖️ 裁判判决: {debate['verdict']}")
    print(f"     置信度: {debate['confidence']:.0f}/100")
    print(f"{'='*70}")

    # 周期建议
    fit = result["cycle_fit"]
    advice = EconomicCycle.cycle_advice(cycle["name"])
    if name in advice.get("首选", []):
        print(f"  ✅ {name}是{cycle['name']}首选品种")
    elif name in advice.get("回避", []):
        print(f"  ⚠️ {name}在{cycle['name']}应回避")
    elif fit == 2:
        print(f"  ✅ 周期强匹配")
    elif fit == 0:
        print(f"  ⚠️ 周期不匹配,最高只能观察")
    else:
        print(f"  🟡 周期中性")


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "黄金"

    # 特殊: 黄金加现货对比
    if target == "黄金":
        spot = fetch_gold_spot()
        if spot:
            print(f"💰 现货黄金(gold-api.com): ${spot:,.2f}/oz")

    result = analyze(target)
    print_report(result)
