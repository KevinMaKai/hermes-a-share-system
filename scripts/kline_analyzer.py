#!/usr/bin/env python3
"""
K线 + 成交量分析模块
提供：K线形态 / 量价关系 / 支撑阻力 / 综合信号
集成到 quant_decision.py 的技术面层(L4)
"""

def is_bullish_engulfing(po, pc, o, c):
    prev_b = pc-po; curr_b = c-o
    return prev_b<0 and curr_b>0 and o<=pc and c>=po

def is_bearish_engulfing(po, pc, o, c):
    prev_b = pc-po; curr_b = c-o
    return prev_b>0 and curr_b<0 and o>=pc and c<=po

def is_hammer(o,c,h,l):
    b=abs(c-o)
    if b==0: return False
    return (min(o,c)-l)>=b*2 and (h-max(o,c))<=b*0.3

def is_shooting_star(o,c,h,l):
    b=abs(c-o)
    if b==0: return False
    return (h-max(o,c))>=b*2 and (min(o,c)-l)<=b*0.3

def is_doji(o,c):
    b=abs(c-o)
    return b/c<0.001 if c!=0 else b<0.001

def is_marubozu(o,c,h,l,bullish=True):
    b=abs(c-o)
    if b==0: return False
    if bullish: return (h-c)/b<0.1 and (o-l)/b<0.1
    else: return (h-o)/b<0.1 and (c-l)/b<0.1

def candlestick_analysis(opens,highs,lows,closes):
    if len(closes)<2: return {"patterns":[],"signal":"数据不足"}
    l=len(closes)-1; o,c,h,ll=opens[l],closes[l],highs[l],lows[l]
    po,pc,ph,pl=opens[l-1],closes[l-1],highs[l-1],lows[l-1]
    patterns=[]
    if is_bullish_engulfing(po,pc,o,c):
        patterns.append({"name":"看涨吞没","type":"bullish","strength":7})
    if is_bearish_engulfing(po,pc,o,c):
        patterns.append({"name":"看跌吞没","type":"bearish","strength":7})
    if is_hammer(o,c,h,ll):
        pos="底部" if c<sum(closes[-20:])/20 else "中位"
        patterns.append({"name":"锤子线","type":"bullish","strength":5 if pos=="底部" else 3})
    if is_shooting_star(o,c,h,ll):
        pos="顶部" if c>sum(closes[-20:])/20 else "中位"
        patterns.append({"name":"射击之星","type":"bearish","strength":5 if pos=="顶部" else 3})
    if is_doji(o,c):
        patterns.append({"name":"十字星","type":"neutral","strength":4})
    if is_marubozu(o,c,h,ll,True):
        patterns.append({"name":"光头阳线","type":"bullish","strength":6})
    if is_marubozu(o,c,h,ll,False):
        patterns.append({"name":"光头阴线","type":"bearish","strength":6})
    if len(closes)>=3:
        if all(closes[i]>closes[i-1] for i in range(l-2,l+1)):
            patterns.append({"name":"三连阳","type":"bullish","strength":4})
        if all(closes[i]<closes[i-1] for i in range(l-2,l+1)):
            patterns.append({"name":"三连阴","type":"bearish","strength":4})
    bs=sum(p['strength'] for p in patterns if p['type']=='bullish')
    brs=sum(p['strength'] for p in patterns if p['type']=='bearish')
    sig="🟢偏多" if bs>brs+3 else ("🔴偏空" if brs>bs+3 else ("🟡观望" if patterns else "无形态"))
    return {"patterns":patterns,"bull_score":bs,"bear_score":brs,"signal":sig}

def volume_price_analysis(opens,highs,lows,closes,volumes):
    if len(closes)<20 or len(volumes)<20: return {"signal":"数据不足"}
    l=len(closes)-1
    rc=closes[l-4:l+1]; rv=volumes[l-4:l+1]
    pc_5=closes[l-19:l-4]; pv_5=volumes[l-19:l-4]
    if not rc or not pc_5: return {"signal":"数据不足"}
    t5=(rc[-1]-rc[0])/rc[0]*100 if rc[0]>0 else 0
    arv=sum(rv)/len(rv) if rv else 0; apv=sum(pv_5)/len(pv_5) if pv_5 else 1
    vratio=arv/apv if apv>0 else 1
    signs=[]
    if t5>2 and vratio>1.3:
        signs.append({"type":"bullish","name":"量价齐升","desc":f"+{t5:.1f}%放量{vratio:.1f}x"})
    elif t5>2 and vratio<0.8:
        signs.append({"type":"bearish","name":"量价背离","desc":f"+{t5:.1f}%缩量{vratio:.1f}x"})
    if t5<-3 and vratio<0.8:
        signs.append({"type":"neutral","name":"价跌量缩","desc":f"{t5:.1f}%缩量{vratio:.1f}x"})
    elif t5<-3 and vratio>1.5:
        signs.append({"type":"bearish","name":"放量下跌","desc":f"{t5:.1f}%放量{vratio:.1f}x"})
    if abs(t5)<1.5 and vratio<0.7:
        signs.append({"type":"neutral","name":"缩量横盘","desc":"等待方向"})
    if len(volumes)>=21:
        a20=sum(volumes[-21:-1])/20; tv=volumes[-1]
        vs=tv/a20 if a20>0 else 1
        if vs>3 and abs(t5)>3:
            signs.append({"type":"bullish" if t5>0 else "bearish","name":"巨量异动","desc":f"{vs:.1f}x均量"})
    return {"trend_5d":round(t5,2),"vol_ratio":round(vratio,2),"signals":signs or [{"type":"neutral","name":"量价正常"}]}

def support_resistance(highs,lows,closes):
    if len(closes)<20: return {"supports":[],"resistances":[],"signal":"数据不足"}
    l=len(closes)-1; cur=closes[-1]
    ma20=sum(closes[-20:])/20
    ma60=sum(closes[-60:])/60 if len(closes)>=60 else None
    supports=[]; resistances=[]
    # MA support/resistance
    if cur>ma20: supports.append({"level":round(ma20,3),"distance":round((cur-ma20)/cur*100,1),"type":"MA20"})
    else: resistances.append({"level":round(ma20,3),"distance":round((ma20-cur)/cur*100,1),"type":"MA20"})
    if ma60:
        if cur>ma60: supports.append({"level":round(ma60,3),"distance":round((cur-ma60)/cur*100,1),"type":"MA60"})
        else: resistances.append({"level":round(ma60,3),"distance":round((ma60-cur)/cur*100,1),"type":"MA60"})
    # Recent low/high
    rl=min(lows[-20:]); rh=max(highs[-20:])
    if rl<cur: supports.append({"level":round(rl,3),"distance":round((cur-rl)/cur*100,1),"type":"20日低"})
    if rh>cur: resistances.append({"level":round(rh,3),"distance":round((rh-cur)/cur*100,1),"type":"20日高"})
    supports.sort(key=lambda x:x['level'],reverse=True)
    resistances.sort(key=lambda x:x['level'])
    ns=supports[0]['distance'] if supports else 99
    nr=resistances[0]['distance'] if resistances else 99
    sig="🟢接近支撑" if ns<3 else ("🟡接近阻力" if nr<3 else "🟡中间区域")
    return {"current":round(cur,3),"supports":supports[:3],"resistances":resistances[:3],"ma20":round(ma20,3),"ma60":round(ma60,3) if ma60 else None,"signal":sig}

def comprehensive_kline_check(opens,highs,lows,closes,volumes):
    """综合K线+量价→决策检查点列表"""
    if len(closes)<20: return [("K量分析","PASS","数据不足")],{}
    checks=[]; m={}
    candle=candlestick_analysis(opens,highs,lows,closes)
    m['kline_sig']=candle['signal']
    m['kline_pats']=[p['name'] for p in candle.get('patterns',[])]
    bear=[p for p in candle.get('patterns',[]) if p['type']=='bearish']
    bull=[p for p in candle.get('patterns',[]) if p['type']=='bullish']
    if bear and candle.get('bear_score',0)>=7:
        checks.append(("K线形态","WARN",f"看跌:{bear[0]['name']}"))
    elif bull and candle.get('bull_score',0)>=7:
        checks.append(("K线形态","PASS",f"看涨:{bull[0]['name']}"))
    elif candle.get('patterns'):
        checks.append(("K线形态","PASS",candle['patterns'][0]['name']))
    else: checks.append(("K线形态","PASS","无显著"))
    vp=volume_price_analysis(opens,highs,lows,closes,volumes)
    m['vp_sigs']=[s['name'] for s in vp.get('signals',[])]
    m['vol_ratio']=vp.get('vol_ratio')
    m['trend_5d']=vp.get('trend_5d')
    bad=[s for s in vp.get('signals',[]) if s['type']=='bearish']
    if bad and '放量下跌' in bad[0].get('name',''):
        checks.append(("量价关系","FAIL","放量下跌"))
    elif bad:
        checks.append(("量价关系","WARN",bad[0]['name']))
    else:
        ns=vp.get('signals',[{}])[0].get('name','正常')
        checks.append(("量价关系","PASS",ns))
    sr=support_resistance(highs,lows,closes)
    m['supports']=[(s['level'],s['type'],s['distance']) for s in sr.get('supports',[])[:2]]
    m['resistances']=[(r['level'],r['type'],r['distance']) for r in sr.get('resistances',[])[:2]]
    m['sr_sig']=sr['signal']
    ns_d=sr['supports'][0]['distance'] if sr['supports'] else 99
    checks.append(("支撑位","PASS" if ns_d<10 else "WARN",f"距支撑{ns_d}%"))
    return checks,m


# ============================================================
# 五、CAN SLIM 突破检测 (欧奈尔 — 2026-07-18新增)
# ============================================================

def can_slim_breakout(closes, volumes, highs):
    """
    CAN SLIM S=Supply/Demand 突破检测
    
    突破条件(三者全满足):
      ① 收盘价突破近20日MA，RSI>50（趋势确认）
      ② 当日放量(>20日均量×1.5)（资金确认）
      ③ 距MA60<+15%（非追高）
    
    返回: (signal, conditions_met, detail)
      "triple_break": 三重突破 → 🟢买入信号
      "double_break": 双重突破 → 🟡关注
      "no_break": 未突破
    """
    if len(closes) < 60 or len(volumes) < 20:
        return ("no_break", 0, "数据不足")
    
    import math
    
    # MA20
    ma20 = sum(closes[-20:]) / 20
    # MA60
    ma60 = sum(closes[-60:]) / 60
    # 20日均量
    avg_vol20 = sum(volumes[-20:]) / 20
    
    price = closes[-1]
    vol = volumes[-1]
    
    met = 0
    details = []
    
    # ① MA20突破 + RSI>50
    above_ma20 = price > ma20
    # 简化RSI
    gains = sum(max(0, closes[i]-closes[i-1]) for i in range(-14, 0) if i < len(closes) and i >= -len(closes))
    losses = sum(max(0, closes[i-1]-closes[i]) for i in range(-14, 0) if i < len(closes) and i >= -len(closes))
    avg_gain = gains / 14
    avg_loss = losses / 14
    if avg_loss > 0:
        rsi = 100 - (100 / (1 + avg_gain / avg_loss))
    else:
        rsi = 100
    
    if above_ma20 and rsi > 50:
        met += 1
        details.append(f"突破MA20(RSI={rsi:.0f})")
    
    # ② 放量确认
    if vol > avg_vol20 * 1.5:
        met += 1
        details.append(f"放量{vol/avg_vol20:.1f}x")
    
    # ③ 距MA60<15%
    if ma60 > 0 and (price - ma60) / ma60 * 100 < 15:
        met += 1
        details.append(f"距MA60 {(price-ma60)/ma60*100:+.1f}%")
    
    if met == 3:
        return ("triple_break", 3, "CAN SLIM突破→" + "; ".join(details))
    elif met >= 2:
        return ("double_break", 2, "二重突破→" + "; ".join(details))
    else:
        return ("no_break", met, "未突破(" + "; ".join(details) + ")" if details else "无信号")
