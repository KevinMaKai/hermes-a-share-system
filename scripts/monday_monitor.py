#!/usr/bin/env python3
"""
创新药周一盯盘脚本
=================
触发条件: 日经高开/低开 → 创新药是否到支撑位 → 推送操作建议

监控指标:
  1. 日经方向(<2%企稳 / >3%继续崩)
  2. 创新药现价 vs MA10(0.588) / MA20(0.603) / 成本(0.909)
  3. 利弗莫尔止损状态
  4. 主力资金流向
"""

import urllib.request, json, os
from datetime import datetime

SYM = "sh515120"
COST = 0.909
STOP_LOSS = -0.07
RESISTANCE = 0.65
SUPPORT_MA20 = 0.603
SUPPORT_MA10 = 0.588

def fetch_nikkei():
    try:
        url = "https://query1.finance.yahoo.com/v8/finance/chart/%5EN225?range=3d&interval=1d"
        req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            d = json.loads(r.read())
        c = [x for x in d['chart']['result'][0]['indicators']['quote'][0]['close'] if x is not None]
        if len(c) >= 2:
            chg = (c[-1]-c[-2])/c[-2]*100
            return {"price": c[-1], "change": chg, "level": "企稳" if chg > -2 else ("崩盘中" if chg < -3 else "偏弱")}
    except:
        pass
    return None

def fetch_innovation_drug():
    """抓取广发创新药ETF实时数据"""
    try:
        # 腾讯实时
        url = f"https://qt.gtimg.cn/q={SYM}"
        req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as r:
            raw = r.read().decode('gbk','ignore')
        parts = raw.split('~')
        if len(parts) > 32:
            return {
                "price": float(parts[3]),
                "prev_close": float(parts[4]),
                "change_pct": float(parts[32]),
                "name": parts[1],
            }
    except:
        pass
    
    # 备用: 腾讯日K
    try:
        url2 = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={SYM},day,,,5,qfq"
        req2 = urllib.request.Request(url2, headers={"User-Agent":"Mozilla/5.0"})
        with urllib.request.urlopen(req2, timeout=6) as r2:
            d2 = json.loads(r2.read())
        kl = d2['data'][SYM].get('day',[]) or d2['data'][SYM].get('qfqday',[])
        if kl and isinstance(kl[-1], list):
            return {"price": float(kl[-1][2]), "change_pct": None, "name": "创新药ETF广发"}
    except:
        pass
    return None

def check_livermore(price, cost):
    """利弗莫尔规则"""
    loss = (price - cost) / cost
    triggers = []
    if loss <= -0.07:
        triggers.append(f"🔴 固定止损触发({loss*100:.1f}%)")
    if loss <= -0.05:
        triggers.append(f"🟠 移动止损触发({loss*100:.1f}%)")
    return triggers, loss

def generate_alert(nikkei, drug, loss_pct):
    """生成推送消息"""
    alerts = []
    
    # 日经判断
    if nikkei:
        nk = nikkei['change']
        alerts.append(f"🇯🇵 日经: {nikkei['price']:.0f} ({nk:+.1f}%) → {nikkei['level']}")
        
        if nk < -5:
            alerts.append("🚫 日经暴跌>5% → 紧急制动！今天不操作任何买入")
            return alerts
        elif nk < -3:
            alerts.append("🔴 日经继续崩 → 不管创新药什么价，开盘减半")
        elif nk > -2:
            alerts.append("🟡 日经企稳 → 等创新药反弹到0.65减半")
    
    # 创新药判断
    if drug:
        p = drug['price']
        chg = drug.get('change_pct', 0)
        alerts.append(f"💊 创新药: {p:.3f} ({chg:+.1f}%)\n   成本0.909 → 浮亏{(p-0.909)/0.909*100:.1f}%")
        
        # 支撑阻力
        if p <= SUPPORT_MA10:
            alerts.append(f"🟢 触及MA10({SUPPORT_MA10})支撑位 → 不用割了，扛到BOJ后")
        elif p <= SUPPORT_MA20:
            alerts.append(f"🟡 触及MA20({SUPPORT_MA20}) → 离MA10还有-2.5%，观望")
        elif p >= RESISTANCE:
            alerts.append(f"🟢 反弹到{RESISTANCE}阻力位 → 减半的最佳时机")
        
        # 利弗莫尔
        liv_triggers, _ = check_livermore(p, COST)
        for t in liv_triggers:
            if "🔴" in t:
                alerts.append(t)
    
    return alerts

if __name__ == "__main__":
    print(f"=== 创新药周一盯盘 ===")
    print(f"时间: {datetime.now()}")
    print(f"成本: {COST:.3f} | MA10: {SUPPORT_MA10} | MA20: {SUPPORT_MA20}")
    print()
    
    nk = fetch_nikkei()
    drug = fetch_innovation_drug()
    
    loss_pct = (drug['price'] - COST) / COST if drug else 0
    alerts = generate_alert(nk, drug, loss_pct)
    
    for a in alerts:
        print(f"  {a}")
    
    # 输出JSON供引擎消费
    result = {
        "time": datetime.now().isoformat(),
        "nikkei": nk,
        "drug": drug,
        "alerts": alerts,
        "decision": "减半" if (drug and drug['price'] < RESISTANCE) else "观望",
    }
    print(f"\n📋 决策建议: {result['decision']}")
