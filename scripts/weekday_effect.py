"""
周内效应 v2.0 — 周四陷阱 + 周五企稳逻辑
痛点：创新药周四RSI63+趋势8+价格在MA20上方 → 买完周五砸-7.3%
规则：周四高位不追 / 周五暴跌须企稳确认
"""
from datetime import datetime

def weekday_name():
    wd = datetime.now().weekday()
    return {0:"周一",1:"周二",2:"周三",3:"周四",4:"周五",5:"周六",6:"周日"}[wd], wd

def check(rs, trend, from_low, vs_ma20, day_chg, vol_ratio, mkt_sent, near_spt):
    """统一入口: 返回 (PASS/FAIL, 消息, 周四/周五具体原因)"""
    day, wd = weekday_name()
    
    if wd == 3:  # 周四
        block = False
        reasons = []
        if rs is not None and rs > 50:
            reasons.append(f"RSI={rs}(>50)偏强")
            block = True
        if trend is not None and trend >= 5:
            reasons.append(f"趋势={trend}/10(≥5)")
            block = True
        if vs_ma20 is not None and vs_ma20 > 0:
            reasons.append("价格>MA20")
            block = True
        
        if block:
            at_bottom = from_low is not None and from_low <= 5
            oversold = rs is not None and rs < 30
            weak = trend is not None and trend <= 3
            if (at_bottom and weak) or (oversold and weak):
                return "PASS", f"周四破例:距底{from_low}%+弱势→底部区域"
            return "FAIL", "周四陷阱→"+";".join(reasons[:2])
        return "PASS", "周四无异常(已弱势/低位)"
    
    elif wd == 4:  # 周五
        if mkt_sent >= 85:
            return "PASS", f"极度恐慌{mkt_sent:.0f}→周一反弹"
        
        if day_chg is not None and day_chg <= -3 and mkt_sent >= 55:
            signs = []
            if vol_ratio is not None and vol_ratio < 1.2:
                signs.append("缩量")
            if rs is not None and 25 <= rs <= 60:
                signs.append("RSI平稳")
            if len(signs) >= 1:
                return "PASS", f"跌{day_chg:.1f}%+{'+'.join(signs)}→周一可期"
            return "FAIL", f"跌{day_chg:.1f}%但无企稳信号→等周一停跌"
        
        if day_chg is not None and day_chg <= -2 and near_spt and mkt_sent >= 50:
            return "PASS", f"跌{day_chg:.1f}%+触支撑→试探"
        
        if day_chg is not None and day_chg < -1:
            return "FAIL", f"跌{day_chg:.1f}%但无企稳→等周一"
        return "FAIL", "周五未跌→周末风险→等周一"
    
    elif wd in [5,6]:
        return "FAIL", "非交易日"
    elif wd == 0:
        return "PASS", "周一→下午确认方向后操作"
    return "PASS", f"{day}→无限制"


def check_for_engine(mkt_sent, nikkei, rs, trend, from_low, vs_ma20, day_chg, vol_ratio, near_spt):
    """供quant_decision调用"""
    status, msg = check(rs, trend, from_low, vs_ma20, day_chg, vol_ratio, mkt_sent, near_spt)
    day, _ = weekday_name()
    return [("周内效应", status, msg)], {"weekday": day, "weekday_rule": msg[:20]}
