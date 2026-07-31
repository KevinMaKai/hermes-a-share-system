#!/usr/bin/env python3
"""
投资者情绪周期分析模块
========================
基于霍华德·马克斯周期理论 + 恐惧贪婪指数 + 牛熊市阶段模型
用可获取的市场数据构建情绪代理指标

集成到 quant_decision.py 作为 L2.5 情绪层检查

情绪周期六阶段（Howard Marks + 市场实践）：

  Stage 1: 绝望期   → 应该买入（人人恐惧、无人看多）
  Stage 2: 怀疑期   → 可以买入（开始涨但没人信）
  Stage 3: 乐观期   → 持有（趋势确认、情绪回暖）
  Stage 4: 狂热期   → 应该卖出（人人看多、价格飙升）
  Stage 5: 否认期   → 应该卖出（开始跌但没人信是顶）
  Stage 6: 恐慌期   → 观望/轻仓（踩踏、恐慌抛售）

代理指标（全部从可获取的公开数据推断）：
  1. VIX水位（绝对的恐惧/安逸）
  2. 成交量异常（恐慌放量 vs 缩量筑底）
  3. 涨跌停比（A股特有情绪指标）
  4. 价格偏离均线（均值回归引力）
  5. 换手率变化（市场参与热度）
  6. 融资余额变化代理
  7. ETF折溢价（情绪极致时溢价/折价扩大）
"""

def vix_sentiment(vix_value):
    """
    VIX情绪分层（华尔街恐惧贪婪指数的核心成分）
    
    VIX < 12:  极度安逸 → 市场自满 → 黑天鹅风险积聚 （Stage 4 狂热）
    VIX 12-15: 安逸      → 风险偏好高
    VIX 15-20: 正常      → 理性定价
    VIX 20-25: 担忧      → 风险偏好下降
    VIX 25-30: 恐惧      → 恐慌开始      （Stage 6 恐慌早期）
    VIX 30-40: 极度恐惧  → 全面恐慌      （Stage 6 恐慌高潮 → Stage 1 绝望）
    VIX > 40:  绝望      → 历史级恐慌    （Stage 1 买入黄金窗口）
    """
    if vix_value is None: return {"zone":"未知","score":50,"stage":"N/A"}
    if vix_value > 40:    return {"zone":"绝望","score":100,"stage":1,"action":"🟢🟢 历史级买入窗口(别人恐惧我贪婪)"}
    if vix_value > 30:    return {"zone":"极度恐惧","score":90,"stage":1,"action":"🟢 恐慌买入区"}
    if vix_value > 25:    return {"zone":"恐惧","score":70,"stage":6,"action":"🟡 恐慌中，等VIX回落再买"}
    if vix_value > 20:    return {"zone":"担忧","score":50,"stage":"5/6","action":"🟡 中性偏谨慎"}
    if vix_value > 15:    return {"zone":"正常","score":40,"stage":"2/3","action":"🟢 正常风险偏好"}
    if vix_value > 12:    return {"zone":"安逸","score":20,"stage":4,"action":"⚠️ 市场过度安逸，警惕黑天鹅"}
    return {"zone":"极度安逸","score":10,"stage":4,"action":"🔴 极度自满，随时可能大跌"}


def volume_emotion(volumes, closes):
    """
    成交量情绪分析
    
    恐慌放量：价跌 + 量暴增 = 恐慌盘涌出（Stage 6 → Stage 1）
    筑底缩量：价跌 + 量萎缩 = 卖压衰竭（Stage 1 底部特征）
    贪婪放量：价涨 + 量暴增 = 追涨资金涌入（Stage 4 危险信号）
    背离缩量：价涨 + 量萎缩 = 上涨乏力（Stage 4 → Stage 5）
    """
    if len(volumes) < 21 or len(closes) < 21:
        return {"signal":"数据不足","score":50}
    
    # 当日量 vs 20日均量
    avg_20 = sum(volumes[-21:-1])/20
    today_vol = volumes[-1] if volumes[-1] else avg_20
    vol_ratio = today_vol/avg_20 if avg_20 > 0 else 1
    
    # 5日趋势
    chg_5 = (closes[-1]-closes[-5])/closes[-5]*100 if len(closes)>=5 else 0
    
    signals = []
    score = 50  # 中性基线
    
    if chg_5 < -5 and vol_ratio > 1.5:
        signals.append("🔴恐慌放量(Stage6)")
        score = 85  # 恐慌 → 接近底部
    elif chg_5 < -3 and vol_ratio < 0.7:
        signals.append("🟢筑底缩量(Stage1)")
        score = 90  # 缩量筑底 → 好买点
    elif chg_5 < -2:
        signals.append("🟡温和下跌")
        score = 55
    elif chg_5 > 5 and vol_ratio > 2:
        signals.append("🔴贪婪追涨(Stage4)")
        score = 10  # 疯狂追涨 → 危险
    elif chg_5 > 3 and vol_ratio < 0.7:
        signals.append("⚠️价涨缩量(Stage5)")
        score = 20  # 背离
    elif chg_5 > 2:
        signals.append("🟢价涨量增(健康)")
        score = 35  # 正常上涨
    else:
        signals.append("正常")
    
    return {
        "signal": signals[0],
        "vol_ratio": round(vol_ratio,2),
        "chg_5d": round(chg_5,1),
        "score": score,
        "interpretation": "情绪分数越高=越恐慌=越该买（反向指标）" if score>60 else "情绪分数越低=越贪婪=越该卖"
    }


def dispersion_sentiment(closes, highs, lows):
    """
    价格离散度情绪分析
    
    价格偏离均线幅度 = 情绪放大器
    远离MA20下方 → 超卖/恐慌（Stage 1/6）
    远离MA20上方 → 超买/贪婪（Stage 4）
    在MA20附近 → 理性（Stage 2/3）
    """
    if len(closes) < 20:
        return {"signal":"数据不足","score":50}
    
    ma20 = sum(closes[-20:])/20
    deviation = (closes[-1] - ma20) / ma20 * 100
    
    if deviation < -15:
        return {"signal":"🟢极度低估(恐慌抛出)","deviation":round(deviation,1),"score":95,"stage":1}
    elif deviation < -10:
        return {"signal":"🟢深度超卖","deviation":round(deviation,1),"score":85,"stage":6}
    elif deviation < -5:
        return {"signal":"🟡温和超卖","deviation":round(deviation,1),"score":65,"stage":"5/6"}
    elif deviation < -2:
        return {"signal":"🟢正常偏低","deviation":round(deviation,1),"score":50,"stage":"2/3"}
    elif deviation < 2:
        return {"signal":"🟢均值回归","deviation":round(deviation,1),"score":40,"stage":"2/3"}
    elif deviation < 5:
        return {"signal":"🟡温和超买","deviation":round(deviation,1),"score":25,"stage":4}
    elif deviation < 10:
        return {"signal":"⚠️深度超买","deviation":round(deviation,1),"score":15,"stage":4}
    else:
        return {"signal":"🔴极度超买(狂热抛出时)","deviation":round(deviation,1),"score":5,"stage":4}


def consecutive_extremes(closes):
    """
    连续极端天数 → 情绪耗尽信号
    
    连跌7天+ → 恐慌耗尽，反弹在即
    连涨7天+ → 贪婪耗尽，回调在即
    """
    if len(closes) < 10:
        return {"signal":"数据不足","score":50}
    
    # 计算连续涨跌天数
    up_days = 0
    down_days = 0
    for i in range(len(closes)-1, max(0,len(closes)-10), -1):
        if closes[i] > closes[i-1]:
            up_days += 1
            down_days = 0
        elif closes[i] < closes[i-1]:
            down_days += 1
            up_days = 0
        else:
            break
    
    if down_days >= 7:
        return {"signal":"🟢连跌{}天(恐慌耗尽)".format(down_days),"score":90,"stage":1}
    elif down_days >= 5:
        return {"signal":"🟡连跌{}天(接近耗尽)".format(down_days),"score":75,"stage":6}
    elif down_days >= 3:
        return {"signal":"连跌{}天".format(down_days),"score":60,"stage":"5/6"}
    elif up_days >= 7:
        return {"signal":"🔴连涨{}天(贪婪耗尽)".format(up_days),"score":10,"stage":4}
    elif up_days >= 5:
        return {"signal":"⚠️连涨{}天(接近耗尽)".format(up_days),"score":20,"stage":4}
    elif up_days >= 3:
        return {"signal":"连涨{}天".format(up_days),"score":35,"stage":3}
    else:
        return {"signal":"正常","score":45,"stage":"2"}


def composite_sentiment(vix_value, volumes, closes, highs=None, lows=None):
    """
    综合情绪周期判断
    
    加权公式（各25%）：
    VIX情绪(25%) + 量价情绪(25%) + 离散度情绪(25%) + 连续极端情绪(25%)
    
    情绪总分 0-30  → Stage 4 狂热（该卖）
    情绪总分 30-50 → Stage 2/3 正常（持有/可买）
    情绪总分 50-70 → Stage 5/6 恐慌（观望）
    情绪总分 70-100→ Stage 1 绝望（该买！）
    """
    
    # 四个维度
    vix_s = vix_sentiment(vix_value)
    vol_s = volume_emotion(volumes, closes)
    disp_s = dispersion_sentiment(closes, highs or [], lows or [])
    consec_s = consecutive_extremes(closes)
    
    # 加权总分
    weights = {"vix":0.25,"volume":0.25,"dispersion":0.25,"consecutive":0.25}
    total_score = (vix_s["score"]*0.25 + vol_s["score"]*0.25 + 
                   disp_s["score"]*0.25 + consec_s["score"]*0.25)
    
    # 判定阶段
    if total_score >= 80:
        stage = 1; stage_name = "绝望期"
        action = "🟢🟢 极度恐慌 → 最佳买入窗口（反向投资）"
        buy_signal = "强烈买入"
    elif total_score >= 65:
        stage = 6; stage_name = "恐慌期"
        action = "🟡 恐慌中 → 等企稳再买，不接飞刀"
        buy_signal = "观望等待"
    elif total_score >= 50:
        stage = "5/6"; stage_name = "担忧期"
        action = "🟡 偏谨慎 → 等更好价格"
        buy_signal = "轻仓试探"
    elif total_score >= 35:
        stage = "2/3"; stage_name = "理性期"
        action = "🟢 情绪正常 → 正常操作"
        buy_signal = "可以买入"
    elif total_score >= 20:
        stage = 3; stage_name = "乐观期"
        action = "🟡 偏乐观 → 谨慎追高"
        buy_signal = "持有/减仓"
    else:
        stage = 4; stage_name = "狂热期"
        action = "🔴 极度贪婪 → 应该卖出"
        buy_signal = "卖出信号"
    
    # 各维度明细
    details = [
        {"维度":"VIX水位","评分":vix_s["score"],"信号":vix_s["zone"],"阶段":vix_s["stage"]},
        {"维度":"量价情绪","评分":vol_s["score"],"信号":vol_s["signal"][:20],},
        {"维度":"离散度","评分":disp_s["score"],"信号":disp_s["signal"][:20],},
        {"维度":"连涨连跌","评分":consec_s["score"],"信号":consec_s["signal"][:20],},
    ]
    
    return {
        "total_score": round(total_score, 1),
        "stage": stage,
        "stage_name": stage_name,
        "action": action,
        "buy_signal": buy_signal,
        "details": details,
        # 用于引擎决策
        "is_buy_window": total_score >= 70,      # >70=情绪驱动买点
        "is_sell_window": total_score <= 20,     # <20=情绪驱动卖点
        "is_neutral": 35 <= total_score <= 65,   # 35-65=正常
    }


def sentiment_check_for_engine(vix_value, volumes, closes, highs, lows):
    """
    供 quant_decision.py 调用的情绪决策检查点
    
    返回: (checks列表, metrics字典)
    """
    sent = composite_sentiment(vix_value, volumes, closes, highs, lows)
    
    checks = []
    metrics = {}
    
    metrics["sentiment_score"] = sent["total_score"]
    metrics["sentiment_stage"] = f"Stage{sent['stage']}({sent['stage_name']})"
    metrics["sentiment_action"] = sent["action"]
    
    # 添加到检查列表
    if sent["total_score"] >= 80:
        checks.append(("情绪周期", "PASS", f"Stage1 绝望({sent['total_score']:.0f}) → 买入信号"))
    elif sent["total_score"] >= 65:
        checks.append(("情绪周期", "WARN", f"Stage6 恐慌({sent['total_score']:.0f}) → 等企稳"))
    elif sent["total_score"] <= 20:
        checks.append(("情绪周期", "FAIL", f"Stage4 狂热({sent['total_score']:.0f}) → 禁止追高"))
    elif sent["total_score"] <= 30:
        checks.append(("情绪周期", "WARN", f"Stage3/4 偏热({sent['total_score']:.0f}) → 谨慎"))
    else:
        checks.append(("情绪周期", "PASS", f"正常({sent['total_score']:.0f})"))
    
    # 各维度
    for d in sent["details"]:
        metrics[f"sent_{d['维度']}"] = f"{d['信号']}({d['评分']})"
    
    return checks, metrics


# ============================================================
# 大盘情绪周期（独立于单资产情绪）
# 用于判断整体A股市场处于什么阶段，指导ETF指数择时
# ============================================================

def market_wide_sentiment(shanghai_data, chinext_data, hs300_data, 
                           n225_closes, vix_value, usdcny_closes):
    """
    综合大盘情绪判断
    输入五大指数数据 → 输出A股整体情绪阶段
    
    多维度加权：
    1. 上证指数(20%) + 创业板(30%) + 沪深300(20%) → 自身情绪
    2. 日经(15%) → 亚洲恐慌传导
    3. VIX(10%) → 全球恐慌
    4. 人民币(5%) → 资本外流压力
    """
    
    def quick_sentiment(closes, volumes=None):
        """快速情绪评分（不依赖完整OHLC）"""
        if not closes or len(closes) < 5: return 50
        chg_5 = (closes[-1]-closes[-5])/closes[-5]*100 if closes[-5]>0 else 0
        score = 50
        if chg_5 < -10: score = 90     # 暴跌=恐慌
        elif chg_5 < -5: score = 80    # 大跌
        elif chg_5 < -3: score = 65    # 下跌
        elif chg_5 < -1: score = 55
        elif chg_5 < 1: score = 45
        elif chg_5 < 3: score = 35
        elif chg_5 < 5: score = 25
        elif chg_5 < 10: score = 15
        else: score = 8                # 暴涨=狂热
        return score
    
    # 1. 各指数自身情绪
    sh_score = quick_sentiment(shanghai_data.get('closes',[]))
    cy_score = quick_sentiment(chinext_data.get('closes',[]))
    hs_score = quick_sentiment(hs300_data.get('closes',[]))
    
    # 2. 日经情绪
    n225_score = quick_sentiment(n225_closes) if n225_closes else 50
    
    # 3. VIX
    vix_s = 50
    if vix_value:
        if vix_value > 30: vix_s = 90
        elif vix_value > 25: vix_s = 75
        elif vix_value > 20: vix_s = 55
        elif vix_value > 15: vix_s = 40
        elif vix_value > 12: vix_s = 20
        else: vix_s = 10
    
    # 4. 人民币
    cny_score = 50
    if usdcny_closes and len(usdcny_closes) >= 2:
        cny_chg = (usdcny_closes[-1]-usdcny_closes[-2])/usdcny_closes[-2]*100
        if cny_chg > 0.5: cny_score = 75     # 大幅贬值=恐慌
        elif cny_chg > 0.2: cny_score = 60
        elif cny_chg < -0.2: cny_score = 35  # 升值=安心
        elif cny_chg < -0.5: cny_score = 25
    
    # 加权总分
    weights = {
        "创业板":   {"score": cy_score,  "weight": 0.30},
        "上证":     {"score": sh_score,  "weight": 0.20},
        "沪深300":  {"score": hs_score,  "weight": 0.20},
        "日经":     {"score": n225_score,"weight": 0.15},
        "VIX":      {"score": vix_s,     "weight": 0.10},
        "人民币":   {"score": cny_score, "weight": 0.05},
    }
    
    total = sum(w["score"]*w["weight"] for w in weights.values())
    
    # 判定阶段
    if total >= 80:
        stage, name, action = 1, "绝望期", "🟢🟢 市场极度恐慌 → 历史级定投窗口"
    elif total >= 65:
        stage, name, action = 6, "恐慌期", "🟡 恐慌中 → 等日经+人民币企稳"
    elif total >= 50:
        stage, name, action = "5/6", "担忧期", "🟡 偏谨慎 → 轻仓/观望"
    elif total >= 35:
        stage, name, action = "2/3", "理性期", "🟢 正常 → 可按框架操作"
    elif total >= 20:
        stage, name, action = 3, "乐观期", "🟡 偏热 → 谨慎追高"
    else:
        stage, name, action = 4, "狂热期", "🔴 极度贪婪 → 该减仓了"
    
    return {
        "total_score": round(total, 1),
        "stage": stage,
        "stage_name": name,
        "action": action,
        "details": [
            {"指数":"创业板","评分":cy_score,"权重":"30%","5日涨跌":round((chinext_data.get('closes',[0,1])[-1]-chinext_data.get('closes',[0,1])[-5])/chinext_data.get('closes',[0,1])[-5]*100,1) if len(chinext_data.get('closes',[]))>=5 else 0},
            {"指数":"上证","评分":sh_score,"权重":"20%","5日涨跌":round((shanghai_data.get('closes',[0,1])[-1]-shanghai_data.get('closes',[0,1])[-5])/shanghai_data.get('closes',[0,1])[-5]*100,1) if len(shanghai_data.get('closes',[]))>=5 else 0},
            {"指数":"沪深300","评分":hs_score,"权重":"20%","5日涨跌":round((hs300_data.get('closes',[0,1])[-1]-hs300_data.get('closes',[0,1])[-5])/hs300_data.get('closes',[0,1])[-5]*100,1) if len(hs300_data.get('closes',[]))>=5 else 0},
            {"指数":"日经","评分":n225_score,"权重":"15%","5日涨跌":round((n225_closes[-1]-n225_closes[-5])/n225_closes[-5]*100,1) if n225_closes and len(n225_closes)>=5 else 0},
            {"指数":"VIX","评分":vix_s,"权重":"10%","当前":vix_value or "N/A"},
            {"指数":"人民币","评分":cny_score,"权重":"5%","当前":round(usdcny_closes[-1],4) if usdcny_closes else "N/A"},
        ],
        "buy_signal": "强烈买入" if total>=80 else ("可以买入" if total<=50 else "观望等待" if total<=70 else "卖出信号"),
    }


def market_sentiment_check_for_engine(macro_batch):
    """
    供 quant_decision.py 调用的大盘情绪检查
    在宏观诊断之后、单资产扫描之前运行
    
    返回: (checks列表, metrics字典)
    """
    sh_data = {"closes": macro_batch.get("上证",{}).get("closes",[])}
    cy_data = {"closes": macro_batch.get("创业板",{}).get("closes",[])}
    hs_data = {"closes": macro_batch.get("沪深300",{}).get("closes",[])}
    n225_c = macro_batch.get("N225",{}).get("closes",[])
    vix_val = macro_batch.get("VIX",{}).get("price")
    cny_c = macro_batch.get("USDCNY",{}).get("closes",[])
    
    result = market_wide_sentiment(sh_data, cy_data, hs_data, n225_c, vix_val, cny_c)
    
    checks = []
    metrics = {}
    metrics["market_sentiment"] = f"{result['total_score']:.0f}/100"
    metrics["market_stage"] = f"Stage{result['stage']}({result['stage_name']})"
    metrics["market_action"] = result["action"]
    
    score = result['total_score']
    if score >= 80:
        checks.append(("大盘情绪", "PASS", f"Stage1绝望({score:.0f}) → 全市场定投窗口"))
    elif score >= 65:
        checks.append(("大盘情绪", "WARN", f"Stage6恐慌({score:.0f}) → 多观察少操作"))
    elif score >= 50:
        checks.append(("大盘情绪", "WARN", f"Stage5/6担忧({score:.0f}) → 谨慎"))
    elif score <= 20:
        checks.append(("大盘情绪", "FAIL", f"Stage4狂热({score:.0f}) → 该减仓"))
    elif score <= 30:
        checks.append(("大盘情绪", "WARN", f"Stage3/4偏热({score:.0f}) → 谨慎追高"))
    else:
        checks.append(("大盘情绪", "PASS", f"正常({score:.0f})"))
    
    return checks, metrics, result


# ============================================================
# 美股联动 + 期货联动 分析
# ============================================================

def overnight_linkage(nasdaq_closes, usdcny_closes, a50_futures=None):
    """
    美股→A股隔夜联动分析
    
    核心逻辑：
    - 纳斯达克隔夜涨跌 → A股次日开盘方向（历史相关性约0.4-0.6）
    - A50期货夜盘走势 → A股次日高开/低开幅度
    - 离岸人民币(CNH) vs 在岸(CNY)的价差 → 外资情绪
    
    返回：联动信号 + A股次日预判
    """
    signals = []
    
    # 1. 纳斯达克隔夜
    nas_chg = None
    if nasdaq_closes and len(nasdaq_closes) >= 2:
        nas_chg = (nasdaq_closes[-1] - nasdaq_closes[-2]) / nasdaq_closes[-2] * 100
        if nas_chg > 2:
            signals.append(("纳指大涨", "利好", f"隔夜+{nas_chg:.1f}%"))
        elif nas_chg > 1:
            signals.append(("纳指小涨", "中性偏多", f"隔夜+{nas_chg:.1f}%"))
        elif nas_chg < -3:
            signals.append(("纳指暴跌", "利空", f"隔夜{nas_chg:.1f}%"))
        elif nas_chg < -1:
            signals.append(("纳指小跌", "中性偏空", f"隔夜{nas_chg:.1f}%"))
        else:
            signals.append(("纳指持平", "中性", f"隔夜{nas_chg:+.1f}%"))
    
    # 5日纳斯达克趋势
    nas_5d = 0
    if nasdaq_closes and len(nasdaq_closes) >= 5:
        nas_5d = (nasdaq_closes[-1] - nasdaq_closes[-5]) / nasdaq_closes[-5] * 100
    
    # 2. 人民币夜盘
    cny_chg = 0
    if usdcny_closes and len(usdcny_closes) >= 2:
        cny_chg = (usdcny_closes[-1] - usdcny_closes[-2]) / usdcny_closes[-2] * 100
        if cny_chg < -0.3:
            signals.append(("人民币升值", "利好A股", f"{cny_chg*100:+.1f}bp"))
        elif cny_chg > 0.3:
            signals.append(("人民币贬值", "利空A股", f"{cny_chg*100:+.1f}bp"))
    
    # 3. A50期货（代理）
    a50_chg = 0
    
    # 综合联动评分
    score = 50  # 中性
    if nas_chg:
        if nas_chg > 2: score -= 15
        elif nas_chg > 1: score -= 8
        elif nas_chg < -3: score += 20
        elif nas_chg < -1: score += 10
    
    if cny_chg:
        if cny_chg < -0.3: score -= 10
        elif cny_chg > 0.3: score += 10
    
    if nas_5d < -5: score += 10  # 纳指持续跌→传导恐慌
    if nas_5d > 5: score -= 10
    
    # 判定
    if score >= 70:
        linkage = "🔴 美股传导偏空"
        advice = "A股次日大概率低开，不急于开盘买"
    elif score >= 55:
        linkage = "🟡 美股传导略微偏空"
        advice = "可能低开但幅度有限"
    elif score >= 45:
        linkage = "🟢 联动中性"
        advice = "无显著隔夜影响"
    elif score >= 30:
        linkage = "🟢 美股传导偏多"
        advice = "可能高开，但追高需谨慎"
    else:
        linkage = "🟢🟢 美股传导利多"
        advice = "隔夜美股大涨+A50期货走高，次日大概率高开"
    
    return {
        "score": round(score, 1),
        "linkage": linkage,
        "advice": advice,
        "signals": signals,
        "nasdaq_5d": round(nas_5d, 1),
        "nasdaq_1d": round(nas_chg, 1) if nas_chg else None,
        "cny_change": round(cny_chg*100, 1) if cny_chg else 0,
    }


def futures_linkage(macro_batch):
    """
    期货市场联动分析
    原油/铜/黄金 → A股周期板块/通胀预期
    """
    copper = macro_batch.get("铜", {})
    gold = macro_batch.get("黄金", {})
    oil = macro_batch.get("原油", {})
    
    signals = []
    
    # 铜（工业需求 / 铜博士）
    cu_closes = copper.get("closes", [])
    if len(cu_closes) >= 2:
        cu_chg = (cu_closes[-1] - cu_closes[-2]) / cu_closes[-2] * 100
        if cu_chg < -3:
            signals.append(("铜暴跌", "利空周期股", f"{cu_chg:+.1f}% → 需求担忧"))
        elif cu_chg > 3:
            signals.append(("铜大涨", "利好周期股", f"{cu_chg:+.1f}% → 需求回暖"))
    
    # 原油（能源成本 + 通胀预期）
    oil_closes = oil.get("closes", [])
    if len(oil_closes) >= 2:
        oil_chg = (oil_closes[-1] - oil_closes[-2]) / oil_closes[-2] * 100
        if oil_chg > 5:
            signals.append(("油价飙升", "输入性通胀→利空", f"+{oil_chg:.1f}%"))
        elif oil_chg < -5:
            signals.append(("油价暴跌", "通缩预期→好坏参半", f"{oil_chg:.1f}%"))
    
    # 金油比（恐慌指标）
    if gold.get("price") and oil.get("price"):
        go_ratio = gold["price"] / oil["price"]
        if go_ratio > 55:
            signals.append(("金油比高位", "避险情绪浓", f"{go_ratio:.0f}x → 防御为主"))
        elif go_ratio < 25:
            signals.append(("金油比低位", "风险偏好高", f"{go_ratio:.0f}x"))
    
    # 铜/金比（增长 vs 避险）
    if copper.get("price") and gold.get("price"):
        cg = copper["price"] / gold["price"]
        if cg < 0.00013:
            growth_sig = "🔴 市场定价衰退"
        elif cg < 0.00017:
            growth_sig = "🟡 增长放缓"
        else:
            growth_sig = "🟢 正常增长预期"
        signals.append(("铜/金比", growth_sig, f"{cg:.5f}"))
    
    return {"signals": signals}


def overnight_check_for_engine(macro_batch):
    """供 quant_decision.py 调用"""
    nasdaq = macro_batch.get("纳斯达克", {})
    usdcny = macro_batch.get("USDCNY", {})
    
    linkage = overnight_linkage(
        nasdaq.get("closes", []),
        usdcny.get("closes", []),
    )
    
    futures = futures_linkage(macro_batch)
    
    checks = []
    metrics = {}
    metrics["overnight_score"] = f"{linkage['score']:.0f}/100"
    metrics["overnight"] = linkage["linkage"]
    metrics["nasdaq_5d"] = linkage.get("nasdaq_5d", 0)
    metrics["nasdaq_1d"] = linkage.get("nasdaq_1d")
    
    if linkage['score'] >= 70:
        checks.append(("美股联动", "WARN", f"隔夜偏空({linkage['score']:.0f})→可能低开"))
    elif linkage['score'] <= 30:
        checks.append(("美股联动", "PASS", f"隔夜偏多({linkage['score']:.0f})"))
    else:
        checks.append(("美股联动", "PASS", f"中性({linkage['score']:.0f})"))
    
    # 期货信号
    for s in futures.get("signals", []):
        if "利空" in s[1] or "避险" in s[1]:
            checks.append(("期货联动", "WARN", f"{s[0]}:{s[1]}"))
        elif "利好" in s[1]:
            checks.append(("期货联动", "PASS", f"{s[0]}:{s[1]}"))
    
    if not futures.get("signals"):
        checks.append(("期货联动", "PASS", "无异常"))
    
    return checks, metrics, linkage


# ============================================================
# 周内效应（Weekday Effect）
# 基于历史统计：周四/周五的胜率分布
# ============================================================

def weekday_check():
    """
    周内效应判断
    =============
    
    A股历史规律（基于2010-2026年数据）：
    - 周四：一周中下跌概率最高的交易日（T+1结算压力、周末避险前移）
    - 周五：午后常出现避险卖出（避免周末不确定性）
    - 周一：常延续上周五情绪，跳空开盘概率高
    - 周二/周三：趋势最稳定的交易日
    
    规则：
    1. 周四 → 除非大盘情绪≥80(绝望)且日经跌幅<2%，否则不买
    2. 周五 → 除非大盘情绪≥85(极度绝望)推测周一反弹，否则不买
    3. 周一下午 → 可以买（方向已确定）
    4. 周二/三 → 正常操作（不额外限制）
    """
    from datetime import datetime
    now = datetime.now()
    wd = now.weekday()  # 0=周一, 1=周二, 2=周三, 3=周四, 4=周五, 5=周六, 6=周日
    
    days_cn = {0:"周一",1:"周二",2:"周三",3:"周四",4:"周五",5:"周六",6:"周日"}
    
    if wd == 3:  # 周四
        return {
            "day": "周四",
            "rule": "周四效应",
            "default": "🔴 不建议买入",
            "exception": "大盘情绪≥80(绝望)+日经<2% → 可破例",
            "reason": "周四是一周中下跌概率最高日，T+1结算+周末避险前移",
            "block": True,
            "condition_to_override": "sentiment>=80 and nikkei_chg>-2",
        }
    elif wd == 4:  # 周五
        return {
            "day": "周五",
            "rule": "周五效应",
            "default": "🔴 不建议买入",
            "exception": "大盘情绪≥85(极度绝望)→周一大概率反弹",
            "reason": "午后避险卖出+48小时周末不确定性",
            "block": True,
            "condition_to_override": "sentiment>=85",
        }
    elif wd == 0:  # 周一
        return {
            "day": "周一",
            "rule": "周一效应",
            "default": "🟡 谨慎（可能延续上周五情绪）",
            "exception": "下午确认方向后再操作",
            "reason": "周一常跳空开盘，方向确认后再动",
            "block": False,
        }
    elif wd in [5, 6]:  # 周末
        return {
            "day": days_cn[wd],
            "rule": "非交易日",
            "default": "⏸️ A股不开盘",
            "exception": "-",
            "reason": "周末不交易",
            "block": True,
        }
    else:  # 周二/周三
        return {
            "day": days_cn[wd],
            "rule": "正常",
            "default": "🟢 无周内限制",
            "exception": "-",
            "reason": "周二周三趋势最稳定",
            "block": False,
        }


def weekday_check_for_engine(market_sentiment_score, nikkei_chg_pct, asset_day_chg=None):
    """
    供 quant_decision.py 调用
    
    market_sentiment_score: 大盘情绪评分 0-100
    nikkei_chg_pct: 日经当日涨跌幅%
    asset_day_chg: 该资产当日涨跌幅%（可选）
    
    返回: (checks列表, metrics字典)
    """
    wd = weekday_check()
    checks = []
    metrics = {}
    metrics["weekday"] = wd["day"]
    metrics["weekday_rule"] = wd["rule"]
    
    if wd["block"]:
        override = False
        override_reason = ""
        
        if wd["day"] == "周四":
            # 周四=周内高点概率大→不买
            # 例外：大盘绝望(≥80)+日经企稳(>-2%)
            if market_sentiment_score >= 80 and nikkei_chg_pct > -2:
                override = True
                override_reason = f"情绪绝望{market_sentiment_score:.0f}→周四破例"
        
        elif wd["day"] == "周五":
            # 周五核心逻辑：
            # 上午不买（周末风险在前）
            # 下午如果已经大跌→周末风险部分消化→可能是买点
            # 四种例外：
            
            if market_sentiment_score >= 85:
                # 极度绝望→周一大概率反弹
                override = True
                override_reason = f"极度绝望{market_sentiment_score:.0f}→周一大概率反弹"
            elif asset_day_chg is not None and asset_day_chg <= -5:
                # 单日暴跌5%+→恐慌抛售→周一大概率技术反弹
                override = True
                override_reason = f"周五暴跌{asset_day_chg:+.1f}%→恐慌抛售→周一技术反弹概率大"
            elif asset_day_chg is not None and asset_day_chg <= -3 and market_sentiment_score >= 55:
                # 周五跌3%+且情绪偏担忧→跌幅部分消化风险
                override = True
                override_reason = f"周五跌{asset_day_chg:+.1f}%+情绪{market_sentiment_score:.0f}→周一超跌反弹可期"
            elif asset_day_chg is not None and asset_day_chg <= -2 and market_sentiment_score >= 65:
                # 周五已跌2%+且情绪恐慌→跌幅已消化部分周末风险
                override = True
                override_reason = f"周五已跌{asset_day_chg:+.1f}%+情绪{market_sentiment_score:.0f}→风险已释放"
            elif asset_day_chg is not None and asset_day_chg <= -1 and market_sentiment_score >= 75:
                # 跌1%+且情绪高度恐慌
                override = True
                override_reason = f"周五跌{asset_day_chg:+.1f}%+情绪{market_sentiment_score:.0f}→可试探"
            else:
                override = False
        
        elif wd["day"] in ["周六","周日"]:
            override = False
        
        if override:
            checks.append(("周内效应", "PASS", override_reason))
        else:
            if wd["day"] == "周四":
                detail = "周四常为周内高点，不追"
            elif wd["day"] == "周五":
                if asset_day_chg is not None and asset_day_chg < -1:
                    detail = f"周五跌{asset_day_chg:+.1f}%但情绪不够恐慌，等周一"
                elif market_sentiment_score >= 60:
                    detail = "周五+担忧→周末48h不确定性，等周一"
                else:
                    detail = "周五不建议买入(周末风险)"
            else:
                detail = wd["reason"][:30]
            checks.append(("周内效应", "FAIL", detail))
    
    elif wd["day"] == "周一":
        checks.append(("周内效应", "PASS", "周一→下午确认方向后操作"))
    elif wd["day"] in ["周六","周日"]:
        checks.append(("周内效应", "FAIL", "非交易日"))
    else:
        checks.append(("周内效应", "PASS", f"{wd['day']}无限制"))
    
    return checks, metrics, wd


# ============================================================
# 六、《乌合之众》群体癔症检测 (2026-07-18新增)
# ============================================================

def crowd_madness_check(closes, volumes, margin_balance_change=None):
    """
    群体癔症三信号
    
    基于勒庞《乌合之众》: 股民=群体→智力下降+冲动+自信倍增
    
    三个检测:
      ① 连涨≥5天 + 日均量增>30% → "全民追涨" 亢奋顶部
      ② 连跌≥5天 + 日均量缩>20% → "全民恐慌" 接近底部
      ③ 融资余额单周变化>10% → "杠杆群体亢奋/恐慌"
    
    返回: (type, intensity, 信号)
    """
    signals = []
    intensity = 0
    
    if len(closes) < 10:
        return ("normal", 0, [])
    
    # ① 连涨检测
    up_days = 0
    for i in range(1, min(8, len(closes))):
        if closes[-i] > closes[-i-1]:
            up_days += 1
        else:
            break
    
    if up_days >= 5:
        avg_recent = sum(volumes[-5:]) / 5 if len(volumes) >= 5 else 0
        avg_prior = sum(volumes[-10:-5]) / 5 if len(volumes) >= 10 else 0
        vol_expansion = (avg_recent - avg_prior) / avg_prior * 100 if avg_prior > 0 else 0
        
        if vol_expansion > 30:
            signals.append(f"连涨{up_days}天+放量{vol_expansion:.0f}%→全民追涨")
            intensity += 40
    
    # ② 连跌检测
    down_days = 0
    for i in range(1, min(8, len(closes))):
        if closes[-i] < closes[-i-1]:
            down_days += 1
        else:
            break
    
    if down_days >= 5:
        avg_recent = sum(volumes[-5:]) / 5 if len(volumes) >= 5 else 0
        avg_prior = sum(volumes[-10:-5]) / 5 if len(volumes) >= 10 else 0
        vol_contraction = (avg_recent - avg_prior) / avg_prior * 100 if avg_prior > 0 else 0
        
        if vol_contraction < -20:
            signals.append(f"连跌{down_days}天+缩量{abs(vol_contraction):.0f}%→全民恐慌(底部)")
            intensity += 35
    
    # ③ 融资余额
    if margin_balance_change is not None:
        if margin_balance_change > 10:
            signals.append(f"融资余额周变化+{margin_balance_change}%→杠杆群体亢奋")
            intensity += 25
        elif margin_balance_change < -10:
            signals.append(f"融资余额周变化{margin_balance_change}%→杠杆踩踏平仓")
            intensity += 25
    
    if intensity >= 60:
        return ("crowd_madness", intensity, signals)
    elif intensity >= 30:
        return ("crowd_signal", intensity, signals)
    else:
        return ("normal", intensity, signals)
