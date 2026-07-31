"""
资本流向追踪模块 (L7.5)
=======================
追踪：北向资金 / 外资 / 机构 / 主力

数据源优先级：
  主：East Money 北向资金 API（免费、实时）
  备：人民币+DXY+VIX 代理模型
  补：ETF 份额变化、成交量异常
"""

import urllib.request, json, re, os
from datetime import datetime

# ============================================================
# 零、资金流加速度（解决静态阈值盲区）
# ============================================================

def flow_acceleration(flow_series, window=5):
    """
    资金流加速度: (今日 - N日均) / abs(N日均)
    正=流出减速/流入加速(边际改善)
    负=流出加速/流入减速(边际恶化)
    零=无变化
    数据 < window天 → 返回 None
    
    Args:
        flow_series: list of float, 按时间升序排列的资金流数值
        window: 计算均值的窗口天数 (默认5)
    
    Returns:
        float or None: 加速度值，None表示数据不足
    """
    if not flow_series or len(flow_series) < window:
        return None
    
    recent = flow_series[-window:]
    today_val = recent[-1]
    avg_val = sum(recent) / window
    
    if avg_val == 0:
        return 0.0  # 均值恰好为零时，避免除零，视为无变化
    
    return (today_val - avg_val) / abs(avg_val)


# ============================================================
# 一、北向资金（沪深港通）
# ============================================================

def fetch_northbound_flow():
    """
    抓取北向资金当日净流入/流出
    东方财富公开API（免费、无需Key）
    返回: {date, 沪股通, 深股通, 合计, direction, consecutive_days}
    """
    results = {"source": "EastMoney", "available": False}
    # 尝试 HTTPS
    try:
        url = "https://push2.eastmoney.com/api/qt/kamt.kline/get?fields1=f1,f2,f3,f4&fields2=f51,f52,f53,f54&klt=101&lmt=10"
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"
        })
        with urllib.request.urlopen(req, timeout=10) as r:
            d = json.loads(r.read())
        klines = d.get("data", {}).get("klines", [])
        if klines:
            flows = []
            for k in klines:
                p = k.split(',')
                if len(p) >= 4:
                    flows.append({
                        "date": p[0].split(' ')[0] if ' ' in p[0] else p[0],
                        "沪股通": float(p[1]) if p[1] != '-' else 0,
                        "深股通": float(p[2]) if len(p) > 2 and p[2] != '-' else 0,
                        "total": float(p[-1]) if p[-1] != '-' else 0,
                    })
            if flows:
                today = flows[-1]
                # 连续流入/流出天数
                consecutive = 0
                for f in reversed(flows):
                    if f['total'] > 0:
                        if consecutive >= 0: consecutive += 1
                        else: break
                    elif f['total'] < 0:
                        if consecutive <= 0: consecutive -= 1
                        else: break
                results = {
                    "source": "EastMoney",
                    "available": True,
                    "today": today,
                    "direction": "🟢净流入" if today['total'] > 0 else "🔴净流出" if today['total'] < 0 else "平衡",
                    "amount_billion": round(today['total'] / 100000000, 2),
                    "consecutive_days": abs(consecutive),
                    "consecutive_direction": "流入" if consecutive > 0 else "流出",
                    "recent_5d": flows[-5:],
                }
    except Exception as e:
        results["error"] = str(e)[:100]
    return results


def northbound_proxy(cny_change, dxy_change, vix_level, nikkei_change):
    """
    北向资金代理模型（当EastMoney不可用时）
    逻辑权重：
    - 人民币升值(DXY不变或下跌) → 40%权重 → 北向流入
    - 美元走弱 → 25%权重 → 全球资金流向新兴市场
    - VIX较低(<20) → 20%权重 → 风险偏好高
    - 日经稳定(不暴跌) → 15%权重 → 亚洲市场联动正常
    返回: direction + confidence
    """
    signals = []
    confidence = 50  # 基线
    # 1. 人民币 (最强信号)
    if cny_change and cny_change < -0.2:
        signals.append("人民币升值→外资流入倾向↑")
        confidence += 20
    elif cny_change and cny_change > 0.3:
        signals.append("人民币贬值→外资流出倾向↑")
        confidence -= 20
    # 2. 美元
    if dxy_change and dxy_change < -0.2:
        signals.append("美元走弱→新兴市场受益")
        confidence += 15
    elif dxy_change and dxy_change > 0.3:
        signals.append("美元走强→新兴市场承压")
        confidence -= 15
    # 3. VIX
    if vix_level:
        if vix_level < 15:
            signals.append("VIX低→风险偏好高")
            confidence += 10
        elif vix_level > 25:
            signals.append("VIX高→恐慌→外资撤离")
            confidence -= 20
    # 4. 日经
    if nikkei_change and nikkei_change < -3:
        signals.append("日经暴跌→亚洲联动→外资谨慎")
        confidence -= 15
    confidence = max(0, min(100, confidence))
    if confidence >= 65:
        direction = "🟢北向流入(推断)"
    elif confidence >= 45:
        direction = "🟡北向平衡(推断)"
    elif confidence >= 30:
        direction = "🟡北向偏流出(推断)"
    else:
        direction = "🔴北向流出(推断)"
    return {
        "source": "代理模型",
        "available": True,
        "direction": direction,
        "confidence": confidence,
        "signals": signals,
    }


# ============================================================
# 二、ETF份额变化（机构申赎）
# ============================================================

def etf_flow_analysis(volumes, closes, lookback=10):
    """
    ETF份额变化代理（成交量趋势）
    - 放量上涨 = 资金涌入
    - 放量下跌 = 恐慌出逃
    - 缩量下跌 = 没人接盘
    - 缩量上涨 = 惜售/主力控盘
    """
    if len(volumes) < lookback + 5:
        return {"signal": "数据不足"}
    # 近5日 vs 前5日
    recent_vol = sum(volumes[-5:]) / 5
    prior_vol = sum(volumes[-10:-5]) / 5
    vol_change = (recent_vol - prior_vol) / prior_vol * 100 if prior_vol > 0 else 0
    # 价格方向
    recent_price_chg = (closes[-1] - closes[-5]) / closes[-5] * 100 if len(closes) >= 5 else 0
    # 判断
    if vol_change > 30 and recent_price_chg > 2:
        return {"signal": "🟢资金涌入", "type": "bullish", 
                "desc": f"放量+{vol_change:.0f}%配合涨{recent_price_chg:.1f}%",
                "action": "机构可能在加仓"}
    elif vol_change > 30 and recent_price_chg < -2:
        return {"signal": "🔴恐慌出逃", "type": "bearish",
                "desc": f"放量+{vol_change:.0f}%配合跌{recent_price_chg:.1f}%",
                "action": "机构/外资可能在减仓"}
    elif vol_change < -20 and recent_price_chg < -2:
        return {"signal": "🟡缩量阴跌", "type": "neutral",
                "desc": f"缩量{vol_change:.0f}%配合跌{recent_price_chg:.1f}%",
                "action": "无人接盘，继续等"}
    elif vol_change < -20 and recent_price_chg > 0:
        return {"signal": "🟢缩量反弹", "type": "bullish",
                "desc": f"缩量{vol_change:.0f}%配合涨{recent_price_chg:.1f}%",
                "action": "空头衰竭，可试探"}
    elif vol_change > 20:
        return {"signal": "🟡放量波动", "type": "neutral",
                "desc": f"放量+{vol_change:.0f}%",
                "action": "资金博弈中，观望"}
    else:
        return {"signal": "🟢量能平稳", "type": "neutral",
                "desc": "成交量无异常变化",
                "action": "无机构大动作"}


# ============================================================
# 三、纳入引擎的检查点
# ============================================================

def capital_flow_check_for_engine(macro_batch, asset_volumes, asset_closes):
    """
    供 quant_decision.py 调用
    返回: (checks列表, metrics字典)
    """
    checks = []
    metrics = {}
    # 1. 北向资金
    nb = fetch_northbound_flow()
    if nb.get("available"):
        metrics["northbound"] = f"{nb['direction']} ¥{nb.get('amount_billion',0):.1f}亿"
        metrics["nb_consecutive"] = f"连续{nb.get('consecutive_days',0)}天{nb.get('consecutive_direction','?')}"
        today = nb.get("today", {})
        total_flow = today.get("total", 0)
        consec = nb.get("consecutive_days", 0)
        consec_dir = nb.get("consecutive_direction", "")
        # 聪明资金权重最高 → 强烈流出直接FAIL
        if total_flow < -10000000000:  # >¥100亿净流出 → 直接FAIL
            checks.append(("北向资金", "FAIL", f"🔴净流出¥{abs(nb['amount_billion']):.0f}亿(>100亿)→聪明资金跑路"))
        elif total_flow < -5000000000:  # >¥50亿净流出 → FAIL
            checks.append(("北向资金", "FAIL", f"净流出¥{abs(nb['amount_billion']):.0f}亿(>50亿)→资金面承压"))
        elif total_flow < -2000000000:  # >¥20亿净流出 → WARN
            checks.append(("北向资金", "WARN", f"净流出¥{abs(nb['amount_billion']):.0f}亿"))
        elif consec >= 3 and consec_dir == "流出":  # 连3天流出 → FAIL
            checks.append(("北向资金", "FAIL", f"连续{consec}天流出→趋势性撤离"))
        elif consec >= 5 and consec_dir == "流出":  # 连5天 → 已经FAIL过了
            checks.append(("北向资金", "FAIL", f"连续{consec}天流出→加速撤离"))
        elif total_flow > 5000000000:  # >¥50亿流入 → PASS强
            checks.append(("北向资金", "PASS", f"🟢净流入¥{nb['amount_billion']:.0f}亿→聪明钱抄底"))
        elif total_flow > 500000000:  # >¥5亿 → PASS
            checks.append(("北向资金", "PASS", f"净流入¥{nb['amount_billion']:.1f}亿"))
        elif total_flow > 0:
            checks.append(("北向资金", "PASS", f"微流入¥{nb['amount_billion']:.1f}亿"))
        else:
            checks.append(("北向资金", "PASS", "平衡"))
    else:
        # 代理模型
        cny_closes = macro_batch.get("USDCNY", {}).get("closes", [])
        dxy_closes = macro_batch.get("DXY", {}).get("closes", [])
        vix_p = macro_batch.get("VIX", {}).get("price")
        n225_closes = macro_batch.get("N225", {}).get("closes", [])
        cny_chg = (cny_closes[-1]-cny_closes[-2])/cny_closes[-2]*100 if len(cny_closes) >=2 else 0
        dxy_chg = (dxy_closes[-1]-dxy_closes[-2])/dxy_closes[-2]*100 if len(dxy_closes) >=2 else 0
        nk_chg = (n225_closes[-1]-n225_closes[-2])/n225_closes[-2]*100 if len(n225_closes) >=2 else 0
        proxy = northbound_proxy(cny_chg, dxy_chg, vix_p, nk_chg)
        metrics["northbound"] = proxy["direction"]
        metrics["nb_confidence"] = f"{proxy['confidence']}/100"
        if proxy["confidence"] >= 65:
            checks.append(("北向代理", "PASS", f"{proxy['direction']}(置信度{proxy['confidence']})"))
        elif proxy["confidence"] < 25:
            checks.append(("北向代理", "FAIL", f"{proxy['direction']}(置信度{proxy['confidence']})→聪明钱大概率在撤"))
        elif proxy["confidence"] < 40:
            checks.append(("北向代理", "WARN", f"{proxy['direction']}(置信度{proxy['confidence']})"))
        else:
            checks.append(("北向代理", "PASS", f"{proxy['direction']}(置信度{proxy['confidence']})"))
    # 2. ETF/机构资金
    flow = etf_flow_analysis(asset_volumes, asset_closes)
    metrics["etf_flow"] = flow["signal"]
    metrics["etf_flow_action"] = flow.get("action", "")
    ft = flow.get("type", "neutral")
    if ft == "bearish":
        checks.append(("机构资金", "WARN", f"{flow.get('signal','?')}→{flow.get('action','')}"))
    elif ft == "bullish" and "涌入" in flow.get("signal", ""):
        checks.append(("机构资金", "PASS", f"{flow.get('signal','')}→{flow.get('action','')}"))
    else:
        checks.append(("机构资金", "PASS", flow.get("signal","正常")))
    # 3. 人民币（外资最直接的领先指标）
    if cny_chg < -0.2:
        checks.append(("人民币信号", "PASS", f"升值{cny_chg*100:.0f}bp→外资流入"))
    elif cny_chg > 0.3:
        checks.append(("人民币信号", "WARN", f"贬值{cny_chg*100:.0f}bp→外资流出压力"))
    # 资金面汇总：如果有FAIL → 所有资产加警告
    capital_fails = sum(1 for _, s, _ in checks if s == "FAIL")
    if capital_fails > 0:
        checks.append(("聪明钱", "WARN", f"资金面{capital_fails}项预警→优先参考"))
    return checks, metrics, nb


# ============================================================
# 四、机构/主力资金（实时板块资金流向）
# ============================================================

# 概念板块 → EastMoney BK代码映射
SECTOR_BK_MAP = {
    "创新药":     "BK1041",
    "半导体设备":  "BK1036",  # 半导体
    "半导体芯片":  "BK0900",  # 芯片
    "机器人":     "BK0890",
    "人工智能":    "BK0800",
    "算力":       "BK1134",
    "云计算":     "BK0579",
    "5G通信":     "BK0508",
    "科创50":     "BK0999",
    "稀有金属":    "BK0465",
    "机床":       "BK1135",
    "恒生科技":    "BK1079",
    "大数据":     "BK0637",
    "医药":       "BK0463",
    "白酒":       "BK0477",
    "消费":       "BK0466",
    "养殖":       "BK0474",
    "中证500":    "BK0700",
    "沪深300":    "BK0500",
    "创业板":     "BK0457",
}

def fetch_sector_main_force(etf_name):
    """
    获取ETF对应概念板块的主力资金流向
    返回: {name, main_force_亿, super_large_亿, large_亿, direction, signal}
    FAIL条件(聪明钱否决)：
    - 主力净流出 > 100亿 → FAIL（板块资金出逃）
    - 主力净流出 > 50亿 + 超大单流出 → FAIL
    - 超大单净流出 > 50亿 → WARN（机构大户在撤）
    """
    bkcode = SECTOR_BK_MAP.get(etf_name)
    if not bkcode:
        return {"name": etf_name, "available": False, "reason": "无对应板块"}
    try:
        url = f"https://push2.eastmoney.com/api/qt/stock/fflow/daykline/get?lmt=5&klt=1&fields1=f1,f2,f3,f7&fields2=f51,f52,f53,f54,f55,f56,f57&secid=90.{bkcode}"
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://data.eastmoney.com/"
        })
        with urllib.request.urlopen(req, timeout=6) as r:
            d = json.loads(r.read())
        kl = d.get("data", {}).get("klines", [])
        if not kl:
            return {"name": etf_name, "available": False, "reason": "API无数据"}
        parts = kl[-1].split(',')
        main_force = float(parts[1]) if len(parts) > 1 else 0
        small = float(parts[2]) if len(parts) > 2 else 0
        medium = float(parts[3]) if len(parts) > 3 else 0
        large = float(parts[4]) if len(parts) > 4 else 0
        super_large = float(parts[5]) if len(parts) > 5 else 0
        mf_yi = main_force / 1e8
        sl_yi = super_large / 1e8
        lg_yi = large / 1e8
        # 提取5日主力资金流序列（用于加速度计算）
        recent_5d_flows = []
        for k in kl:
            p = k.split(',')
            if len(p) > 1 and p[1] != '-':
                recent_5d_flows.append(float(p[1]))
        # 判断信号
        if main_force < -10000000000:  # >100亿流出
            signal = "FAIL"
            desc = f"🔴主力出逃{mf_yi:.0f}亿(>100亿)→聪明钱全跑了"
        elif main_force < -5000000000 and super_large < 0:  # >50亿+超大单也流出
            signal = "FAIL"
            desc = f"🔴主力{mf_yi:.0f}亿+超大{sl_yi:.0f}亿→机构在跑"
        elif main_force < -5000000000:
            signal = "WARN"
            desc = f"主力净流出{mf_yi:.0f}亿(>50亿)"
        elif super_large < -5000000000:  # 超大单>50亿流出
            signal = "WARN"
            desc = f"超大单净流出{sl_yi:.0f}亿→机构大户减仓"
        elif main_force < -2000000000:
            signal = "WARN"
            desc = f"主力净流出{mf_yi:.0f}亿"
        elif main_force > 5000000000:
            signal = "PASS"
            desc = f"🟢主力净流入{mf_yi:.0f}亿→聪明钱抄底"
        elif main_force > 1000000000:
            signal = "PASS"
            desc = f"主力小幅流入{mf_yi:.1f}亿"
        else:
            signal = "PASS"
            desc = f"主力资金{mf_yi:+.1f}亿(平衡)"
        return {
            "name": etf_name,
            "available": True,
            "date": parts[0] if parts else "?",
            "main_force_yi": round(mf_yi, 1),
            "super_large_yi": round(sl_yi, 1),
            "large_yi": round(lg_yi, 1),
            "signal": signal,
            "desc": desc,
            "direction": "流入" if main_force > 0 else "流出",
            "recent_5d_flows": recent_5d_flows,  # 供加速度计算
        }
    except Exception as e:
        return {"name": etf_name, "available": False, "reason": str(e)[:80]}


def fetch_market_main_force():
    """
    全市场主力资金（上证指数级别，看大方向）
    """
    try:
        url = "https://push2.eastmoney.com/api/qt/stock/fflow/daykline/get?lmt=1&klt=1&fields1=f1,f2,f3,f7&fields2=f51,f52,f53,f54,f55,f56,f57&secid=1.000001"
        req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as r:
            d = json.loads(r.read())
        kl = d.get("data", {}).get("klines", [])
        if kl:
            p = kl[-1].split(',')
            return {
                "date": p[0],
                "主力": round(float(p[1])/1e8, 1) if len(p)>1 else 0,
                "小单": round(float(p[2])/1e8, 1) if len(p)>2 else 0,
                "中单": round(float(p[3])/1e8, 1) if len(p)>3 else 0,
                "大单": round(float(p[4])/1e8, 1) if len(p)>4 else 0,
                "超大单": round(float(p[5])/1e8, 1) if len(p)>5 else 0,
            }
    except: pass
    return {"available": False}


# 更新 capital_flow_check_for_engine，加入机构主力资金
def capital_flow_check_for_engine(macro_batch, asset_volumes, asset_closes, etf_name=None):
    """
    供 quant_decision.py 调用 — 升级版含机构主力资金
    返回: (checks列表, metrics字典)
    """
    import sys
    checks = []
    metrics = {}
    # ==========================================
    # 1. 机构主力资金（最高权重 — 聪明钱否决权）
    # ==========================================
    if etf_name:
        mf = fetch_sector_main_force(etf_name)
        if mf.get("available"):
            metrics["sector_main_force"] = f"{mf['desc']}"
            metrics["mf_direction"] = mf["direction"]
            metrics["mf_super_large"] = f"超大{mf.get('super_large_yi',0):+.1f}亿"
            metrics["mf_large"] = f"大单{mf.get('large_yi',0):+.1f}亿"
            checks.append((f"机构主力({mf.get('date','?')})", mf["signal"], mf["desc"]))
            # 单独标超大单（机构大户动向，权重高）
            if mf.get("super_large_yi", 0) < -50:
                checks.append(("超大单", "FAIL", f"超大单净流出{mf['super_large_yi']:.0f}亿→机构大户撤离"))
            elif mf.get("super_large_yi", 0) < -20:
                checks.append(("超大单", "WARN", f"超大单净流出{mf['super_large_yi']:.0f}亿"))
            elif mf.get("super_large_yi", 0) > 20:
                checks.append(("超大单", "PASS", f"超大单净流入{mf['super_large_yi']:.0f}亿→大资金进场"))
            # —— 行业主力加速度修正（解决静态阈值盲区） ——
            mf_flows = mf.get("recent_5d_flows", [])
            mf_accel = flow_acceleration(mf_flows)
            if mf_accel is not None:
                metrics["mf_acceleration"] = f"{mf_accel:+.2f}"
                if mf["direction"] == "流出":  # 有流出
                    if mf_accel < 0:
                        # 流出加速 → FAIL
                        checks.append(("主力加速度", "FAIL",
                            f"🔴加速度{mf_accel:.2f}→加速出逃(动态检测)"))
                    elif mf_accel > 0:
                        # 流出减速 → WARN（边际改善）
                        checks.append(("主力加速度", "WARN",
                            f"流出减速(加速度{mf_accel:+.2f}→边际改善)"))
                    else:
                        metrics["mf_acceleration"] += " (无变化)"
            else:
                metrics["mf_acceleration"] = "数据不足(<5天)"
        else:
            # 板块API不可用 → 用成交量代理
            flow = etf_flow_analysis(asset_volumes, asset_closes)
            metrics["sector_main_force"] = f"代理:{flow.get('signal','?')}"
            if flow.get("type") == "bearish":
                checks.append(("机构代理", "WARN", f"{flow.get('signal','?')}→机构可能在减仓"))
            else:
                checks.append(("机构代理", "PASS", flow.get('signal','?')))
    # ==========================================
    # 2. 全市场主力（大盘风向标）
    # ==========================================
    mkt = fetch_market_main_force()
    if mkt.get("available", True) and "主力" in mkt:
        metrics["market_main_force"] = f"全市场主力{mkt['主力']:+.0f}亿"
        if mkt["主力"] < -500:
            checks.append(("全市场主力", "WARN", f"全市场主力净流出{mkt['主力']:.0f}亿→系统性减仓"))
    else:
        # 用上证DDE代理
        metrics["market_main_force"] = "N/A"
    # ==========================================
    # 3. 北向资金（原有逻辑 + 加速度修正）
    # ==========================================
    nb = fetch_northbound_flow()
    if nb.get("available"):
        metrics["northbound"] = f"{nb['direction']} ¥{nb.get('amount_billion',0):.1f}亿"
        metrics["nb_consecutive"] = f"连续{nb.get('consecutive_days',0)}天{nb.get('consecutive_direction','?')}"
        today = nb.get("today", {})
        total_flow = today.get("total", 0)
        consec = nb.get("consecutive_days", 0)
        consec_dir = nb.get("consecutive_direction", "")
        # —— 静态阈值（原有逻辑） ——
        if total_flow < -10000000000:
            checks.append(("北向资金", "FAIL", f"🔴净流出¥{abs(nb['amount_billion']):.0f}亿(>100亿)→聪明钱跑路"))
        elif total_flow < -5000000000:
            checks.append(("北向资金", "FAIL", f"净流出¥{abs(nb['amount_billion']):.0f}亿(>50亿)→资金面承压"))
        elif total_flow < -2000000000:
            checks.append(("北向资金", "WARN", f"净流出¥{abs(nb['amount_billion']):.0f}亿"))
        elif consec >= 3 and consec_dir == "流出":
            checks.append(("北向资金", "FAIL", f"连续{consec}天流出→趋势性撤离"))
        elif consec >= 5 and consec_dir == "流出":
            checks.append(("北向资金", "FAIL", f"连续{consec}天流出→加速撤离"))
        elif total_flow > 5000000000:
            checks.append(("北向资金", "PASS", f"🟢净流入¥{nb['amount_billion']:.0f}亿→聪明钱抄底"))
        elif total_flow > 500000000:
            checks.append(("北向资金", "PASS", f"净流入¥{nb['amount_billion']:.1f}亿"))
        elif total_flow > 0:
            checks.append(("北向资金", "PASS", f"微流入¥{nb['amount_billion']:.1f}亿"))
        else:
            checks.append(("北向资金", "PASS", "平衡"))
        # —— 加速度修正（解决静态阈值盲区） ——
        nb_flows_5d = [f['total'] for f in nb.get('recent_5d', [])]
        nb_accel = flow_acceleration(nb_flows_5d)
        if nb_accel is not None:
            metrics["nb_acceleration"] = f"{nb_accel:+.2f}"
            if total_flow < 0:  # 有流出
                if nb_accel < 0:
                    # 流出加速 → FAIL
                    checks.append(("北向加速度", "FAIL",
                        f"🔴加速度{nb_accel:.2f}→加速出逃(动态检测)"))
                elif nb_accel > 0:
                    # 流出减速 → WARN（边际改善）
                    checks.append(("北向加速度", "WARN",
                        f"流出减速(加速度{nb_accel:+.2f}→边际改善)"))
                else:
                    # nb_accel == 0，无变化
                    metrics["nb_acceleration"] += " (无变化)"
        else:
            metrics["nb_acceleration"] = "数据不足(<5天)"
    else:
        cny_closes = macro_batch.get("USDCNY", {}).get("closes", [])
        dxy_closes = macro_batch.get("DXY", {}).get("closes", [])
        vix_p = macro_batch.get("VIX", {}).get("price")
        n225_closes = macro_batch.get("N225", {}).get("closes", [])
        cny_chg = (cny_closes[-1]-cny_closes[-2])/cny_closes[-2]*100 if len(cny_closes) >=2 else 0
        dxy_chg = (dxy_closes[-1]-dxy_closes[-2])/dxy_closes[-2]*100 if len(dxy_closes) >=2 else 0
        nk_chg = (n225_closes[-1]-n225_closes[-2])/n225_closes[-2]*100 if len(n225_closes) >=2 else 0
        proxy = northbound_proxy(cny_chg, dxy_chg, vix_p, nk_chg)
        metrics["northbound"] = proxy["direction"]
        metrics["nb_confidence"] = f"{proxy['confidence']}/100"
        if proxy["confidence"] >= 65:
            checks.append(("北向代理", "PASS", f"{proxy['direction']}(置信度{proxy['confidence']})"))
        elif proxy["confidence"] < 25:
            checks.append(("北向代理", "FAIL", f"{proxy['direction']}(置信度{proxy['confidence']})→聪明钱大概率在撤"))
        elif proxy["confidence"] < 40:
            checks.append(("北向代理", "WARN", f"{proxy['direction']}(置信度{proxy['confidence']})"))
        else:
            checks.append(("北向代理", "PASS", f"{proxy['direction']}(置信度{proxy['confidence']})"))
    # ==========================================
    # 4. ETF/机构资金（量价代理）
    # ==========================================
    flow = etf_flow_analysis(asset_volumes, asset_closes)
    metrics["etf_flow"] = flow["signal"]
    metrics["etf_flow_action"] = flow.get("action", "")
    ft = flow.get("type", "neutral")
    if ft == "bearish":
        checks.append(("机构资金", "WARN", f"{flow.get('signal','?')}→{flow.get('action','')}"))
    elif ft == "bullish" and "涌入" in flow.get("signal", ""):
        checks.append(("机构资金", "PASS", f"{flow.get('signal','')}→{flow.get('action','')}"))
    else:
        checks.append(("机构资金", "PASS", flow.get("signal","正常")))
    # ==========================================
    # 5. 资金面汇总
    # ==========================================
    capital_fails = sum(1 for _, s, _ in checks if s == "FAIL")
    if capital_fails > 0:
        checks.append(("聪明钱", "WARN", f"资金面{capital_fails}项预警→优先参考"))
    return checks, metrics, nb


# ============================================================
# 五、缓存层 — 优先读当日缓存
# ============================================================

def _load_cached_sector_flow():
    """加载当日缓存的行业资金数据"""
    from datetime import datetime
    today = datetime.now().strftime("%Y%m%d")
    cache_path = os.path.expanduser(f"~/.hermes/macro_data/sector_flow_{today}.json")
    if os.path.exists(cache_path):
        try:
            with open(cache_path) as f:
                return json.load(f)
        except: pass
    return None

# Monkey-patch fetch_sector_main_force 优先读缓存
_original_fetch_sector = fetch_sector_main_force

def fetch_sector_main_force_cached(etf_name):
    """先读缓存，缓存没有才调API"""
    cached = _load_cached_sector_flow()
    if cached and etf_name in cached.get("sectors", {}):
        sector_data = cached["sectors"][etf_name]
        if "error" not in sector_data:
            mf_yi = sector_data["主力"]
            sl_yi = sector_data["超大单"]
            lg_yi = sector_data["大单"]
            if mf_yi < -100:
                signal = "FAIL"
                desc = f"🔴主力出逃{mf_yi:.0f}亿(>100亿)→聪明钱全跑了"
            elif mf_yi < -50 and sl_yi < 0:
                signal = "FAIL"
                desc = f"🔴主力{mf_yi:.0f}亿+超大{sl_yi:.0f}亿→机构在跑"
            elif mf_yi < -50:
                signal = "WARN"
                desc = f"主力净流出{mf_yi:.0f}亿(>50亿)"
            elif sl_yi < -50:
                signal = "WARN"
                desc = f"超大单净流出{sl_yi:.0f}亿→机构大户减仓"
            elif mf_yi < -20:
                signal = "WARN"
                desc = f"主力净流出{mf_yi:.0f}亿"
            elif mf_yi > 50:
                signal = "PASS"
                desc = f"🟢主力净流入{mf_yi:.0f}亿→聪明钱抄底"
            elif mf_yi > 10:
                signal = "PASS"
                desc = f"主力小幅流入{mf_yi:.1f}亿"
            else:
                signal = "PASS"
                desc = f"主力资金{mf_yi:+.1f}亿(平衡)"
            return {
                "name": etf_name, "available": True, "cached": True,
                "date": sector_data.get("date", "?"),
                "main_force_yi": round(mf_yi, 1),
                "super_large_yi": round(sl_yi, 1),
                "large_yi": round(lg_yi, 1),
                "signal": signal, "desc": desc,
                "direction": "流入" if mf_yi > 0 else "流出",
            }
    return _original_fetch_sector(etf_name)

# 替换函数
fetch_sector_main_force = fetch_sector_main_force_cached

# 同时更新 capital_flow_check_for_engine 中调用的 fetch_market_main_force 也用缓存
_original_fetch_market = fetch_market_main_force

def fetch_market_main_force_cached():
    cached = _load_cached_sector_flow()
    if cached and cached.get("market_summary"):
        ms = cached["market_summary"]
        if ms:
            ms["available"] = True
            return ms
    return _original_fetch_market()

fetch_market_main_force = fetch_market_main_force_cached
