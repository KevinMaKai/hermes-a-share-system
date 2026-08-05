#!/usr/bin/env python3
"""
多源异构对抗分析框架 v2.0
==========================
基于 Google Agentic Design Patterns (Antonio Gulli, 2025) 的:
  Pattern 5: Multi-Agent Debate (advocate / skeptic / synthesizer)
  Pattern 6: Verifier-Critic (generator → critic → revise)
  Pattern 2: Reflexion (self-correction)  ← v2.0新增

映射到投资分析:
  Advocate(多头)  = 收集所有看涨信号(技术/资金/宏观/周期/历史类比)
  Skeptic(空头)   = 收集所有看跌信号(同源异构)
  Judge(裁判)     = 多空对冲→综合判决→周期过滤→最终结论
  Reflexion(反思) = 裁判判决后自我审视→修正偏差 ← v2.0新增

v2.0升级:
  1. 裁判加权系统: 周期/风险×2.0权重, 技术/估值/历史×1.0, 新闻情绪×1.5
  2. 源7新增: 新闻情绪源(接入news_aggregator.py)
  3. 源4增强: A股专用跨资产信号(北向资金/AH溢价/股债收益差)
  4. 源6扩充: 底部背离/旗形突破/放量突破/恐慌V型等形态
  5. Pattern 2 Reflexion层: 裁判后加自我反思修正

核心原则: 不是让LLM互吵, 而是让异构数据源从不同角度各自独立判决,
         然后对抗碰撞。数据驱动, 不是观点驱动。

使用:
  python3 adversarial_framework.py 黄金
  python3 adversarial_framework.py 半导体设备
"""

import urllib.request, json, math, sys, os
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
        """源3: 经济周期 (EconomicCycle四象限)
        注意: 增长/通胀方向对不同资产类别影响不同,
        不能一刀切地说增长上行=利好。
        """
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

        # 增长/通胀细分 — 按资产类型区分影响
        is_commodity = name in COMMODITY_SYMS
        is_growth_asset = name in ("半导体设备", "机器人", "创新药", "锂电池", "电力")

        if cycle["growth"] == "up":
            if is_commodity:
                # 商品: 增长上行→工业需求增加→利好铜/原油, 对黄金中性偏空(避险需求降低)
                if name == "黄金":
                    signals["bear"].append("全球增长上行→避险需求降低,黄金承压")
                else:
                    signals["bull"].append("全球增长上行→工业需求增加")
            elif is_growth_asset:
                signals["bull"].append("全球增长上行→成长股盈利预期改善")
            else:
                signals["neutral"].append("全球增长上行")
        else:
            if is_commodity:
                if name == "黄金":
                    signals["bull"].append("全球增长下行→避险需求升,黄金受益")
                else:
                    signals["bear"].append("全球增长下行→工业需求减弱")
            else:
                signals["bear"].append("全球增长下行→盈利承压")

        if cycle["inflation"] == "up":
            if name == "黄金":
                # 黄金: 通胀上行→对冲需求→利好(但实际利率方向取决于利率增速)
                signals["bull"].append("通胀上行→黄金对冲需求")
            else:
                signals["bear"].append("通胀上行→实际利率高,压制估值")
        else:
            if name == "黄金":
                signals["bear"].append("通胀下行→黄金对冲需求减弱")
            else:
                signals["bull"].append("通胀下行→实际利率低,利好估值")

        return signals

    @staticmethod
    def source_cross_asset(name, macro_batch):
        """源4: 跨资产信号 (全球+A股双引擎)
        全球链: DXY/美10Y/VIX/铜金比/油金比
        A股链(v2.0新增): 北向资金/AH溢价/股债收益差/恒生科技
        """
        signals = {"bull": [], "bear": [], "neutral": []}

        # ===== 全球链 =====
        is_commodity = name in COMMODITY_SYMS

        # --- 通用信号: 对所有资产都有效 ---
        # 美10Y → 所有风险资产的实际利率成本
        y10 = macro_batch.get("US10Y", {}).get("price")
        if y10:
            if y10 > 4.5:
                signals["bear"].append(f"美10Y={y10:.1f}%→高利率压制风险资产估值")
            elif y10 < 3.5:
                signals["bull"].append(f"美10Y={y10:.1f}%→低利率利好风险资产")
            else:
                signals["neutral"].append(f"美10Y={y10:.1f}%中性")

        # VIX → 全球风险偏好 (对所有资产有效)
        vix = macro_batch.get("VIX", {}).get("price")
        vix_c = macro_batch.get("VIX", {}).get("closes", [])
        if vix_c and len(vix_c) >= 2:
            vix_chg = (vix_c[-1] / vix_c[-2] - 1) * 100
            if vix and vix > 25:
                signals["bull"].append(f"VIX={vix:.0f}恐慌→全球避险情绪升温")
            elif vix and vix < 13:
                signals["bear"].append(f"VIX={vix:.0f}乐观→避险需求低,风险资产承压")
            else:
                signals["neutral"].append(f"VIX={vix:.0f}正常")

        # --- 商品专用信号: 只对黄金/原油/铜等商品触发 ---
        if is_commodity:
            # DXY → 黄金反向 (只对商品有意义)
            dxy_c = macro_batch.get("DXY", {}).get("closes", [])
            if dxy_c:
                dxy_now = dxy_c[-1]
                if dxy_now < 99:
                    signals["bull"].append(f"美元弱(DXY={dxy_now:.1f})→利好黄金")
                elif dxy_now > 103:
                    signals["bear"].append(f"美元强(DXY={dxy_now:.1f})→压制黄金")
                else:
                    signals["neutral"].append(f"美元中性(DXY={dxy_now:.1f})")

            # 铜/金比 → 工业需求 vs 避险 (只对商品有意义)
            cu = macro_batch.get("铜", {}).get("price")
            au = macro_batch.get("黄金", {}).get("price")
            if cu and au:
                cg = cu / au
                if cg < 0.00014:
                    signals["bull"].append("铜金比极低→经济弱,避险需求高")
                elif cg > 0.00020:
                    signals["bear"].append("铜金比高→经济强,风险偏好高,黄金弱")

            # 原油 → 通胀预期 (只对商品有意义)
            oil_c = macro_batch.get("原油", {}).get("closes", [])
            if oil_c and len(oil_c) >= 5:
                oil_now = oil_c[-1]
                oil_5d = (oil_c[-1] / oil_c[-5] - 1) * 100
                if oil_now > 85 and oil_5d > 3:
                    signals["bull"].append("油价飙升→通胀预期升→黄金对冲需求")
                elif oil_now < 65 and oil_5d < -3:
                    signals["neutral"].append("油价下跌→通缩预期→黄金无通胀对冲需求")

        # ===== A股专用跨资产信号 (v2.0新增) =====
        # 对A股ETF/个股,这些信号比铜金比更有价值
        if not is_commodity:
            # 1. 北向资金代理: 用恒生指数vs沪深300的相对强弱作为外资风向标
            hsi_c = macro_batch.get("恒生", {}).get("closes", [])
            csi_c = macro_batch.get("沪深300", {}).get("closes", [])
            if hsi_c and csi_c and len(hsi_c) >= 20 and len(csi_c) >= 20:
                hsi_5d = (hsi_c[-1] / hsi_c[-5] - 1) * 100 if len(hsi_c) >= 5 else 0
                csi_5d = (csi_c[-1] / csi_c[-5] - 1) * 100 if len(csi_c) >= 5 else 0
                rel = hsi_5d - csi_5d  # 港股强于A股=外资偏好上升
                if rel > 1.5:
                    signals["bull"].append(f"港股5日跑赢A股{rel:.1f}%→外资偏好回升")
                elif rel < -1.5:
                    signals["bear"].append(f"港股5日弱于A股{rel:.1f}%→外资可能流出")

            # 2. AH溢价: 用恒生中国企业指数(H股)代理
            # 简化: 如果有沪深300和恒生数据,估算AH相对变化
            if csi_c and hsi_c and len(csi_c) >= 2 and len(hsi_c) >= 2:
                csi_chg = (csi_c[-1] / csi_c[-2] - 1) * 100
                hsi_chg = (hsi_c[-1] / hsi_c[-2] - 1) * 100
                # A强H弱=内资主导(可能是国家队托底)
                if csi_chg > 0.5 and hsi_chg < -0.3:
                    signals["bull"].append("A股强于港股→内资/国家队托底信号")

            # 3. 股债收益差代理: 用10Y国债和沪深300股息率估算
            # 沪深300股息率约2.5%, 10Y国债用US10Y代理(如果无CN10Y)
            cn10y = macro_batch.get("CN10Y", {}).get("price")
            if cn10y and csi_c and len(csi_c) >= 60:
                csi_div = 0.025  # 沪深300平均股息率估计
                spread = cn10y - csi_div * 100
                if spread > 2.0:
                    signals["bull"].append(f"股债收益差={spread:.1f}%→股票性价比突出")
                elif spread < 0.5:
                    signals["bear"].append(f"股债收益差={spread:.1f}%→债券性价比更高")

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
        """源6: 历史类比 (v2.0扩充: 8种技术形态识别)"""
        signals = {"bull": [], "bear": [], "neutral": []}
        if len(closes) < 60:
            signals["neutral"].append("数据不足")
            return signals

        # 计算多维度指标
        mom_20 = (closes[-1] / closes[-20] - 1) * 100
        mom_5 = (closes[-1] / closes[-5] - 1) * 100 if len(closes) >= 5 else 0
        rsi = Tech.rsi(closes)
        low52 = min(closes[-252:] if len(closes) >= 252 else closes)
        high52 = max(closes[-252:] if len(closes) >= 252 else closes)
        fl = (closes[-1] / low52 - 1) * 100
        fh = (closes[-1] / high52 - 1) * 100

        # MACD判断背离
        mdiff, mdea, mbar = Tech.macd(closes)

        # 均线排列
        if len(closes) >= 60:
            ma5 = sum(closes[-5:]) / 5
            ma10 = sum(closes[-10:]) / 10
            ma20 = sum(closes[-20:]) / 20
            ma60 = sum(closes[-60:]) / 60
        else:
            ma5 = ma10 = ma20 = ma60 = closes[-1]

        # ===== 形态1: 极度恐慌底 (原有,保留) =====
        if rsi and rsi < 25 and mom_20 < -10:
            signals["bull"].append(
                f"历史类比: RSI={rsi}+20日跌{mom_20:.0f}%→"
                f"类似2018Q4/2022Q3极度恐慌后反弹概率70%+"
            )

        # ===== 形态2: 顶部信号 (原有,保留) =====
        if rsi and rsi > 75 and mom_20 > 15:
            signals["bear"].append(
                f"历史类比: RSI={rsi}+20日涨{mom_20:.0f}%→"
                f"类似2021Q1/2024Q4顶部信号"
            )

        # ===== 形态3: 黄金坑 (原有,保留) =====
        if fl < 5 and rsi and rsi < 35:
            signals["bull"].append(
                f"历史类比: 地板+超卖→"
                f"类似2019Q1/2023Q1黄金坑形态"
            )

        # ===== 形态4: 底部背离 (v2.0新增) =====
        # 价格创新低但MACD柱缩短=底背离
        if len(closes) >= 30 and mdiff is not None and mbar is not None:
            # 检查近10日内是否有新的价格低点
            recent_low = min(closes[-10:])
            prior_low = min(closes[-30:-10]) if len(closes) >= 30 else closes[-1]
            # MACD柱状图从深负转浅负
            if recent_low < prior_low * 0.98 and mbar > -0.5:
                signals["bull"].append(
                    f"历史类比: 价格新低但MACD柱收窄→"
                    f"底背离,类似2019/1和2022/10反转前兆"
                )

        # ===== 形态5: 多头排列 (v2.0新增) =====
        if ma5 > ma10 > ma20 > ma60 and mom_5 > 0:
            signals["bull"].append(
                f"历史类比: MA5>10>20>60多头排列+5日涨{mom_5:.1f}%→"
                f"类似2020/7和2024/9趋势加速期"
            )

        # ===== 形态6: 空头排列 (v2.0新增) =====
        if ma5 < ma10 < ma20 < ma60 and mom_5 < 0:
            signals["bear"].append(
                f"历史类比: MA5<10<20<60空头排列+5日跌{mom_5:.1f}%→"
                f"类似2015/8和2018/6趋势加速下跌"
            )

        # ===== 形态7: V型反转 (v2.0新增) =====
        if len(closes) >= 15:
            # 5日内暴跌>8%后3日内反弹>5%
            drop_5d = (closes[-5] / closes[-10] - 1) * 100 if len(closes) >= 10 else 0
            bounce_3d = (closes[-1] / closes[-3] - 1) * 100 if len(closes) >= 3 else 0
            if drop_5d < -8 and bounce_3d > 5:
                signals["bull"].append(
                    f"历史类比: 5日跌{drop_5d:.0f}%后3日反弹{bounce_3d:.0f}%→"
                    f"V型反转,类似2020/3和2024/2恐慌后急速修复"
                )

        # ===== 形态8: 旗形整理突破 (v2.0新增) =====
        if len(closes) >= 30:
            # 前20日窄幅波动(波动率<3%),最近3日突破上沿
            range_20 = (max(closes[-20:]) - min(closes[-20:])) / avg(closes[-20:]) * 100
            upper = max(closes[-20:])
            if range_20 < 5 and closes[-1] > upper * 1.02 and mom_5 > 2:
                signals["bull"].append(
                    f"历史类比: 20日窄幅整理(振幅{range_20:.1f}%)+突破上沿→"
                    f"旗形突破,类似2024/10整理后突破"
                )

        # 无信号时输出
        if not any([signals["bull"], signals["bear"]]):
            signals["neutral"].append(
                f"无明确历史类比(20日{mom_20:+.0f}%, RSI={rsi})"
            )

        return signals

    @staticmethod
    def source_news_sentiment(name):
        """源7: 新闻情绪 (v2.0新增 — 接入news_aggregator.py输出)
        读取本地新闻摘要文件,按关键词匹配资产,统计利好/利空条数。
        如果新闻文件不存在,返回中性(不影响debate)。
        """
        signals = {"bull": [], "bear": [], "neutral": []}
        import os
        from datetime import datetime as _dt

        hermes_home = os.path.expanduser("~/.hermes")
        today_str = _dt.now().strftime("%Y%m%d")
        news_file = os.path.join(hermes_home, "macro_data", f"news_digest_{today_str}.json")

        if not os.path.exists(news_file):
            signals["neutral"].append("今日无新闻摘要文件(需运行news_aggregator)")
            return signals

        try:
            with open(news_file, "r", encoding="utf-8") as f:
                news_items = json.load(f)
        except Exception:
            signals["neutral"].append("新闻摘要文件读取失败")
            return signals

        if not news_items:
            signals["neutral"].append("今日新闻摘要为空")
            return signals

        # 资产关键词映射
        ASSET_KEYWORDS = {
            "半导体设备": ["半导体", "芯片", "设备", "晶圆", "封装", "EDA", "GPU"],
            "机器人": ["机器人", "人形", "减速器", "伺服", "自动化"],
            "创新药": ["创新药", "医药", "CXO", "生物", "医保", "临床"],
            "红利低波": ["红利", "股息", "高股息", "低波"],
            "黄金": ["黄金", "金价", "避险", "通胀对冲"],
            "电力": ["电力", "电网", "特高压", "核电"],
            "锂电池": ["锂电池", "锂矿", "碳酸锂", "宁德", "电池"],
        }

        # 利好/利空关键词库
        BULL_KW = ["利好", "大涨", "突破", "创新高", "超预期", "增长", "补贴",
                   "政策支持", "减税", "刺激", "回购", "增持", "获批", "放量",
                   "订单", "国产替代", "突破封锁", "采购", "扩产", "加速"]
        BEAR_KW = ["利空", "暴跌", "下跌", "低于预期", "亏损", "下滑", "裁员",
                   "制裁", "关税", "限制", "调查", "处罚", "退市", "爆雷",
                   "减持", "解禁", "破发", "库存积压", "需求疲软", "价格战"]

        target_kws = ASSET_KEYWORDS.get(name, [name])
        matched_news = []
        bull_count = 0
        bear_count = 0

        for item in news_items:
            title = item.get("title", "")
            if any(kw in title for kw in target_kws):
                matched_news.append(title)
                if any(kw in title for kw in BULL_KW):
                    bull_count += 1
                elif any(kw in title for kw in BEAR_KW):
                    bear_count += 1

        if not matched_news:
            signals["neutral"].append(f"今日新闻中无{name}相关条目(扫描{len(news_items)}条)")
        else:
            if bull_count > bear_count:
                signals["bull"].append(
                    f"新闻情绪偏多: {bull_count}条利好 vs {bear_count}条利空"
                    f"(匹配{len(matched_news)}条相关新闻)"
                )
            elif bear_count > bull_count:
                signals["bear"].append(
                    f"新闻情绪偏空: {bear_count}条利空 vs {bull_count}条利好"
                    f"(匹配{len(matched_news)}条相关新闻)"
                )
            else:
                signals["neutral"].append(
                    f"新闻情绪中性: 利好{bull_count}条/利空{bear_count}条"
                    f"(匹配{len(matched_news)}条相关新闻)"
                )

        return signals


# ===== 源权重定义 (v2.0加权系统) =====
SOURCE_WEIGHTS = {
    "经济周期": 2.0,   # 周期是最高维度的判断,一票否决/强奖
    "风险量化": 2.0,   # 波动率/回撤直接决定持仓风险
    "新闻情绪": 1.5,   # 消息面是短期催化剂
    "跨资产":   1.5,   # 跨资产信号对趋势有领先性
    "技术面":   1.0,   # 标准权重
    "估值面":   1.0,   # 标准权重
    "历史类比": 1.0,   # 标准权重
}


# ===== 对抗辩论 =====
class AdversarialDebate:
    """多空对抗 + 加权裁判 + Reflexion反思 (v2.0)"""

    @staticmethod
    def debate(name, all_sources, cycle_info):
        """
        Pattern 5: Multi-Agent Debate (加权版)
        Advocate(多头) vs Skeptic(空头) → Judge(加权裁判)
        """
        bull_points = []
        bear_points = []
        neutral_points = []
        bull_weighted = 0.0
        bear_weighted = 0.0

        for source_name, signals in all_sources.items():
            w = SOURCE_WEIGHTS.get(source_name, 1.0)
            n_bull = len(signals.get("bull", []))
            n_bear = len(signals.get("bear", []))
            bull_weighted += n_bull * w
            bear_weighted += n_bear * w

            for pt in signals.get("bull", []):
                bull_points.append(f"[{source_name}×{w:.1f}] {pt}")
            for pt in signals.get("bear", []):
                bear_points.append(f"[{source_name}×{w:.1f}] {pt}")
            for pt in signals.get("neutral", []):
                neutral_points.append(f"[{source_name}] {pt}")

        # ===== Judge: 加权裁判 =====
        total_weighted = bull_weighted + bear_weighted

        if total_weighted == 0:
            verdict = "无信号"
            confidence = 0
            ratio = 50
        else:
            # 加权多空比 (0-100, 50=中性)
            ratio = bull_weighted / max(total_weighted, 0.01) * 100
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

        # ===== Pattern 2: Reflexion 自我反思修正 =====
        reflexion = AdversarialDebate._reflexion(
            name, ratio, bull_points, bear_points, cycle_info
        )

        if reflexion["adjustment"] != 0:
            old_ratio = ratio
            ratio = max(0, min(100, ratio + reflexion["adjustment"]))
            direction = "上调" if reflexion["adjustment"] > 0 else "下调"
            verdict += f" → 反思{direction}{abs(reflexion['adjustment'])}"
            confidence = min(100, confidence + 5)  # 反思增加置信度

        return {
            "verdict": verdict,
            "bull_points": bull_points,
            "bear_points": bear_points,
            "neutral_points": neutral_points,
            "bull_score": len(bull_points),
            "bear_score": len(bear_points),
            "bull_weighted": round(bull_weighted, 1),
            "bear_weighted": round(bear_weighted, 1),
            "confidence": round(confidence, 0),
            "ratio": round(ratio, 0),
            "reflexion": reflexion,
        }

    @staticmethod
    def _reflexion(name, ratio, bull_points, bear_points, cycle_info):
        """Pattern 2: Reflexion — 裁判判决后的自我审视
        检查判决是否存在系统性偏差,返回修正值。
        修正值范围: -10 ~ +10
        """
        adjustments = []

        # 规则1: 极端单向共识 = 危险 (所有人看多时反而该警惕)
        n_bull = len(bull_points)
        n_bear = len(bear_points)
        total = n_bull + n_bear
        if total >= 6:
            if ratio > 80 and n_bear == 0:
                adjustments.append(("极端多头无空头信号→警惕群体思维", -5))
            elif ratio < 20 and n_bull == 0:
                adjustments.append(("极端空头无多头信号→可能过度悲观", +5))

        # 规则2: 高风险资产的判决应偏保守
        for pt in bear_points:
            if "极端不稳定" in pt or "历史风险高" in pt:
                if ratio > 55:
                    adjustments.append(("高风险资产不应轻易看多", -5))
                break

        # 规则3: 周期逆风 + 技术面偏多 = 虚假信号
        if cycle_info.get("fit") == 0 and ratio > 50:
            tech_bull = sum(1 for p in bull_points if "[技术面" in p)
            if tech_bull >= 2:
                adjustments.append(("周期逆风下技术面多头可能虚高", -3))

        # 规则4: 多源共识 = 高可信度 (不加修正但记录)
        sources_bull = set()
        for p in bull_points:
            if "]" in p:
                src = p.split("]")[0].strip("[")
                sources_bull.add(src.split("×")[0])
        if len(sources_bull) >= 4 and 55 <= ratio <= 75:
            adjustments.append(("四源以上共识偏多→信号可信度高", +3))

        net_adjust = sum(a[1] for a in adjustments)
        net_adjust = max(-10, min(10, net_adjust))

        return {
            "adjustment": net_adjust,
            "factors": [a[0] for a in adjustments] if adjustments else ["无偏差修正"],
        }


def _summarize_for_critic(name, price, cycle, debate, sources, macro_batch=None):
    """生成分析摘要供对抗审查者审阅 — 精简版,确保不超长"""
    lines = [
        f"资产: {name} | 现价: {price}",
        f"经济周期: {cycle.get('name', '?')} (增长:{cycle.get('growth','?')} 通胀:{cycle.get('inflation','?')})",
        f"引擎判决: {debate.get('verdict', '?')} | 置信度: {debate.get('confidence', '?')}/100",
        f"多头加权: {debate.get('bull_weighted', '?')} | 空头加权: {debate.get('bear_weighted', '?')}",
    ]
    
    # 加入真实宏观数据摘要
    if macro_batch and "_real_macro" in macro_batch:
        real = macro_batch["_real_macro"]
        macro_parts = []
        if real.get("gdp_growth"):
            macro_parts.append(f"GDP={real['gdp_growth']['value']}%")
        if real.get("cpi"):
            macro_parts.append(f"CPI={real['cpi']['value']}%")
        if real.get("unemployment"):
            macro_parts.append(f"失业率={real['unemployment']['value']}%")
        if real.get("fed_rate"):
            macro_parts.append(f"联储利率={real['fed_rate']['value']}%")
        if macro_parts:
            lines.append(f"宏观数据(FRED): {' '.join(macro_parts)}")
    
    lines += ["", "多头信号:"]
    for pt in debate.get("bull_points", [])[:5]:
        lines.append(f"  + {pt[:120]}")
    lines.append("空头信号:")
    for pt in debate.get("bear_points", [])[:5]:
        lines.append(f"  - {pt[:120]}")
    
    return "\n".join(lines)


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
        
        # ===== v2.2: 真实宏观经济数据注入 =====
        # 替代旧引擎用利差/纳指/铜金比"猜"增长方向的做法
        # 直接拉GDP/PMI/CPI/失业率等官方数据
        try:
            from real_macro_fetcher import fetch_all as fetch_real_macro
            real_data = fetch_real_macro()
            macro_batch["_real_macro"] = real_data
        except Exception as e:
            print(f"  ⚠️ 真实宏观数据获取失败: {e}")

    # 经济周期 (v2.2: 优先用真实数据判断)
    if "_real_macro" in macro_batch:
        from real_macro_fetcher import _determine_growth, _determine_inflation, _cycle_quadrant
        real = macro_batch["_real_macro"]
        growth_dir = _determine_growth(real)
        inflation_dir = _determine_inflation(real)
        cycle_name = _cycle_quadrant(growth_dir, inflation_dir)
        
        # 用真实数据构建周期判断
        CYCLE_MAP = {
            "复苏期": {"name": "复苏期", "emoji": "🟢", "growth": growth_dir, "inflation": inflation_dir,
                     "growth_score": 2 if growth_dir == "up" else 0,
                     "inflation_score": -1 if inflation_dir == "down" else 0},
            "过热期": {"name": "过热期", "emoji": "🟡", "growth": growth_dir, "inflation": inflation_dir,
                     "growth_score": 2 if growth_dir == "up" else 0,
                     "inflation_score": 2 if inflation_dir == "up" else 0},
            "滞胀期": {"name": "滞胀期", "emoji": "🔴", "growth": growth_dir, "inflation": inflation_dir,
                     "growth_score": -2 if growth_dir == "down" else 0,
                     "inflation_score": 2 if inflation_dir == "up" else 0},
            "衰退期": {"name": "衰退期", "emoji": "🔵", "growth": growth_dir, "inflation": inflation_dir,
                     "growth_score": -2 if growth_dir == "down" else 0,
                     "inflation_score": -1 if inflation_dir == "down" else 0},
        }
        cycle = CYCLE_MAP.get(cycle_name, EconomicCycle.determine(macro_batch))
        
        # 打印真实数据
        if real.get("ism_pmi"):
            print(f"  🏭 ISM PMI: {real['ism_pmi']['value']}")
        if real.get("gdp_growth"):
            print(f"  📈 GDP: {real['gdp_growth']['value']}%")
        if real.get("cpi"):
            print(f"  💰 CPI: {real['cpi']['value']}%")
        print(f"  → 周期判断(真实数据): {cycle_name} (增长:{growth_dir} 通胀:{inflation_dir})")
    else:
        cycle = EconomicCycle.determine(macro_batch)
    
    cycle_fit = EconomicCycle.asset_fit(name, cycle["name"])

    # ===== 七源异构信号采集 (v2.0: +新闻情绪) =====
    sources = {
        "技术面": SignalSources.source_technical(closes, highs, lows, volumes),
        "估值面": SignalSources.source_valuation(
            price, asset_data.get("52H"), asset_data.get("52L"), name, macro_batch
        ),
        "经济周期": SignalSources.source_macro_cycle(name, macro_batch),
        "跨资产": SignalSources.source_cross_asset(name, macro_batch),
        "风险量化": SignalSources.source_risk_metrics(closes),
        "历史类比": SignalSources.source_historical_analog(name, closes, macro_batch),
        "新闻情绪": SignalSources.source_news_sentiment(name),
    }

    # ===== 对抗辩论 =====
    cycle_info = {"name": cycle["name"], "fit": cycle_fit,
                  "growth": cycle["growth"], "inflation": cycle["inflation"]}
    debate_result = AdversarialDebate.debate(name, sources, cycle_info)

    # ===== Pattern 7: 跨模型对抗审查 (v2.1新增) =====
    # 分析完成后,用不同模型做独立审查,沉淀ICL教训
    critic_review = None
    if os.environ.get("ENABLE_CRITIC", "0") == "1":
        try:
            from adversarial_critic import CriticEngine, print_review
            critic = CriticEngine(current_model=os.environ.get("MAIN_MODEL", "glm"))
            # 生成分析摘要供审查
            analysis_summary = _summarize_for_critic(name, price, cycle, debate_result, sources, macro_batch)
            critic_review = critic.review(analysis_summary, asset_name=name)
        except Exception as e:
            critic_review = {"error": str(e)}

    return {
        "asset": name,
        "type": asset_type,
        "price": price,
        "cycle": cycle,
        "cycle_fit": cycle_fit,
        "sources": sources,
        "debate": debate_result,
        "critic_review": critic_review,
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
          f"通胀:{'↑' if cycle['inflation']=='up' else '↓'}(score={cycle.get('inflation_score', cycle.get('infl_score', 0)):+d})")

    # 多空对抗
    print(f"\n  📊 多空对抗:")
    print(f"     多头信号({debate['bull_score']}条, 加权{debate.get('bull_weighted', '?')}分):")
    for pt in debate["bull_points"]:
        print(f"       🟢 {pt}")
    if not debate["bull_points"]:
        print(f"       (无)")

    print(f"\n     空头信号({debate['bear_score']}条, 加权{debate.get('bear_weighted', '?')}分):")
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

    # Reflexion反思 (v2.0)
    reflexion = debate.get("reflexion", {})
    if reflexion.get("adjustment", 0) != 0:
        print(f"\n  🔍 Reflexion反思:")
        for factor in reflexion.get("factors", []):
            adj_sign = "+" if reflexion["adjustment"] > 0 else ""
            print(f"     • {factor}")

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

    # 对抗审查 (v2.1 Pattern 7)
    critic = result.get("critic_review")
    if critic:
        if "error" in critic:
            print(f"\n  ⚠️ 对抗审查失败: {critic['error']}")
        else:
            from adversarial_critic import print_review
            print_review(critic, name)


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "黄金"
    
    # --critic 开关: 启用跨模型对抗审查
    if "--critic" in sys.argv:
        os.environ["ENABLE_CRITIC"] = "1"
        os.environ["MAIN_MODEL"] = "glm"  # 当前主模型
        sys.argv.remove("--critic")
        target = sys.argv[1] if len(sys.argv) > 1 else target

    # 特殊: 黄金加现货对比
    if target == "黄金":
        spot = fetch_gold_spot()
        if spot:
            print(f"💰 现货黄金(gold-api.com): ${spot:,.2f}/oz")

    result = analyze(target)
    print_report(result)
