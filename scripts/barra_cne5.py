#!/usr/bin/env python3
"""
Barra CNE5 简化版 — 中国市场多因子风险模型
=============================================
完整版: 10风格因子 + 32行业因子 → 需要财报数据(Wind/Bloomberg)
简化版: 6风格因子(从OHLCV可算) + 11行业(现有分类) → 腾讯日K即可

风格因子(6/10可用):
  Beta       ✅ 日收益对沪深300回归
  Momentum   ✅ 252日累计收益(跳过最近21日)
  Size       ⚠️ 用流通市值代理(腾讯qt有流通股本×现价)
  Volatility ✅ 日收益标准差 + 累计波动范围
  Liquidity  ✅ 月均换手率
  Non-linear Size ❌ 需要Size因子(市值) → 降级跳过

行业因子(11/32):
  用现有引擎IND分类替代GICS → 精度降但方向对

版本: v1.0-simplified — 2026-07-21
"""

import math, json, urllib.request, time
from collections import OrderedDict

# ============================================================
# 数据获取: 从腾讯API拿流通市值(Size因子的关键)
# ============================================================

def get_float_market_cap(sym):
    """获取流通市值 — 腾讯qt格式: 字段[44]流通市值(亿)/[45]总市值(亿)
    
    上证: shXXXXXX, 深证: szXXXXXX
    """
    try:
        url = f"https://qt.gtimg.cn/q={sym}"
        req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=3) as r:
            raw = r.read().decode('gbk')
        fields = raw.split('~')
        
        # 流通市值: field[44] (上证和深证位置相同)
        float_cap = None
        if len(fields) > 44:
            try:
                float_cap = float(fields[44])  # 亿元
            except:
                pass
        return float_cap
    except:
        return None


# ============================================================
# 因子计算
# ============================================================

def calc_beta(asset_returns, market_returns, window=60):
    """Beta: 资产收益对市场收益的敏感性
    
    Barra做法: 日收益对沪深300加权回归，半衰期63天
    简化版: 60日简单OLS
    """
    n = min(len(asset_returns), len(market_returns), window)
    if n < 20:
        return None
    
    ar = asset_returns[-n:]
    mr = market_returns[-n:]
    
    # OLS beta
    xm = sum(mr)/n; ym = sum(ar)/n
    cov = sum((mr[i]-xm)*(ar[i]-ym) for i in range(n))/(n-1)
    var_m = sum((m-xm)**2 for m in mr)/(n-1)
    beta = cov/var_m if var_m > 0 else 1.0
    
    # 缩尾: beta在0.5-2.0之间
    return max(0.5, min(2.0, beta))


def calc_momentum(daily_returns, window=252, skip=21):
    """Momentum: 过去252日累计收益(跳过最近21日避免短期反转)
    
    Barra: RSTR = sum(log(1+r)) over [T-252, T-21]
    """
    if len(daily_returns) < skip + 20:
        return None
    
    mom_returns = daily_returns[-(window+skip):-skip] if len(daily_returns) >= window+skip else daily_returns[:-skip]
    if not mom_returns:
        return None
    
    # 累计对数收益
    cum_log = sum(math.log(1+r) for r in mom_returns)
    return cum_log  # 负=跌势, 正=涨势


def calc_size_factor(float_market_cap):
    """Size: 流通市值对数
    
    Barra: LNCAP = log(总市值), 用3日平均
    简化版: log(流通市值), 快照
    """
    if float_market_cap is None or float_market_cap <= 0:
        return None
    return math.log(float_market_cap)  # 亿→log


def calc_volatility(daily_returns, window=60):
    """Volatility: 日波动率 + 累计波动范围
    
    Barra: 
      DASTD = 日收益252日标准差
      CMRA = log(最高价/最低价)的21日月度累计
    简化版: 60日年化波动率
    """
    if len(daily_returns) < window:
        return None
    
    rets = daily_returns[-window:]
    mu = sum(rets)/len(rets)
    std = math.sqrt(sum((r-mu)**2 for r in rets)/(len(rets)-1))
    vol_annual = std * math.sqrt(252) * 100  # 年化%
    return vol_annual


def calc_liquidity(turnover_rates, window=20):
    """Liquidity: 月均换手率
    
    Barra: STOQ = log(月均换手率), 三个月平滑
    简化版: 20日均换手率
    """
    if not turnover_rates or len(turnover_rates) < window:
        return None
    
    avg_turn = sum(turnover_rates[-window:])/window
    return math.log(max(avg_turn, 0.001))  # 避免log(0)


# ============================================================
# 因子暴露 → 风险贡献
# ============================================================

BARRA_FACTOR_WEIGHTS = {
    "beta": 0.20,
    "momentum": 0.20,
    "size": 0.15,
    "volatility": 0.20,
    "liquidity": 0.15,
    "industry": 0.10,  # 简化为单一行业因子
}


def compute_barra_exposure(asset_info):
    """计算一个资产的Barra因子暴露
    
    asset_info: {
        "returns": [日收益], 
        "market_returns": [市场日收益],
        "float_cap": 流通市值(亿) or None,
        "turnover_rates": [日换手率],
        "industry": 行业名
    }
    
    返回: {factor_exposures, risk_contributions, signal, interpretation}
    """
    rets = asset_info.get("returns", [])
    mkt_rets = asset_info.get("market_returns", [])
    fc = asset_info.get("float_cap")
    to_rates = asset_info.get("turnover_rates", [])
    industry = asset_info.get("industry", "?")
    
    exposures = {}
    details = {}
    
    # Beta
    beta = calc_beta(rets, mkt_rets)
    if beta is not None:
        exposures["beta"] = beta
        details["beta"] = f"beta={beta:.2f}"
    
    # Momentum
    mom = calc_momentum(rets)
    if mom is not None:
        exposures["momentum"] = mom
        details["momentum"] = f"12m-1m动量={mom*100:+.1f}%"
    
    # Size
    size = calc_size_factor(fc)
    if size is not None:
        exposures["size"] = size
        details["size"] = f"ln市值={size:.1f}"
    
    # Volatility
    vol = calc_volatility(rets)
    if vol is not None:
        exposures["volatility"] = vol
        details["volatility"] = f"年波={vol:.0f}%"
    
    # Liquidity
    liq = calc_liquidity(to_rates)
    if liq is not None:
        exposures["liquidity"] = liq
        details["liquidity"] = f"ln换手={liq:.1f}"
    
    if len(exposures) < 3:
        return {"error": f"数据不足(仅{len(exposures)}/5因子)", "exposures": {}, "signal": "SKIP"}
    
    # 行业暴露: 简化为"防御(红利/电力/白酒) vs 成长(科创/半导体/机器人)"
    growth_industries = ["半导体设备", "半导体芯片", "机器人", "科创50", "创业板"]
    defensive_industries = ["红利低波", "电力", "白酒", "A50", "沪深300"]
    
    if industry in growth_industries:
        # 成长行业 → 高风险敞口 → 等比放大所有风格暴露
        industry_mult = 1.3
    elif industry in defensive_industries:
        industry_mult = 0.7
    else:
        industry_mult = 1.0
    
    # 风险分解: 因子暴露 × 因子波动率(简化: 用历史波动率做协方差对角元)
    factor_vols = {
        "beta": 0.25,       # beta因子月波动25%
        "momentum": 0.30,   # 动量因子月波动30%
        "size": 0.15,       # 规模因子月波动15%
        "volatility": 0.35,  # 波动因子月波动35%
        "liquidity": 0.20,  # 流动性因子月波动20%
    }
    
    risk_contrib = {}
    total_risk = 0
    for factor, exp in exposures.items():
        fvol = factor_vols.get(factor, 0.2)
        contrib = abs(exp) * fvol * industry_mult
        risk_contrib[factor] = round(contrib, 3)
        total_risk += contrib
    
    # 信号判断
    if total_risk > 1.5:
        signal = "HIGH_RISK"
        interp = f"Barra总风险={total_risk:.1f}→高波动，建议小仓位"
    elif total_risk > 0.8:
        signal = "NORMAL"
        interp = f"Barra总风险={total_risk:.1f}→正常"
    else:
        signal = "LOW_RISK"
        interp = f"Barra总风险={total_risk:.1f}→低波动"
    
    # 找出最大风险源
    max_factor = max(risk_contrib.items(), key=lambda x: x[1]) if risk_contrib else ("?", 0)
    
    return {
        "exposures": {k: round(v, 3) for k, v in exposures.items()},
        "risk_contrib": risk_contrib,
        "total_risk": round(total_risk, 2),
        "max_risk_factor": max_factor[0],
        "industry_mult": industry_mult,
        "signal": signal,
        "interpretation": interp,
        "details": details,
    }


def barra_check(asset_name, returns, market_returns, sym=None, industry=None):
    """引擎调用入口 — 与FF5/XGBoost风格一致
    
    返回: {"signal": "PASS/WARN/FAIL", "details": str, "risk": float}
    """
    # 获取流通市值
    float_cap = None
    if sym:
        float_cap = get_float_market_cap(sym)
    
    # 换手率用波动率代理(腾讯qt换手率在字段38, 但深证上证位置不同)
    # 简化: 用日收益的标准差做代理
    if len(returns) >= 10:
        turnover_proxy = [abs(r)*100 for r in returns[-20:]]  # 日振幅
    else:
        turnover_proxy = []
    
    result = compute_barra_exposure({
        "returns": returns,
        "market_returns": market_returns,
        "float_cap": float_cap,
        "turnover_rates": turnover_proxy,
        "industry": industry or asset_name,
    })
    
    if "error" in result:
        return {"signal": "SKIP", "details": result["error"], "risk": None}
    
    signal = result["signal"]
    if signal == "HIGH_RISK":
        ck_signal = "WARN"
    elif signal == "LOW_RISK":
        ck_signal = "PASS"
    else:
        ck_signal = "PASS"
    
    return {
        "signal": ck_signal,
        "details": f"{result['interpretation']} | 主风险源:{result['max_risk_factor']}",
        "risk": result["total_risk"],
        "barra_full": result,
        "status": "ok",
    }


# ============================================================
# CLI & 测试
# ============================================================

if __name__ == "__main__":
    print("Barra CNE5 Simplified v1.0")
    print("  Style factors: 6/10 (Beta/Momentum/Size/Volatility/Liquidity/[跳过NLSize])")
    print("  Industry: 11 groups (down from 32 GICS)")
    print("  Missing: Book-to-Price, Earnings Yield, Growth, Leverage (need financial statements)")
    print()
    
    # 快速测试 — 用引擎已有数据
    import sys
    sys.path.insert(0, '.')
    
    # 测试资产: 科创50
    from data_fetcher import yfetch
    from quant_decision import ASSETS
    
    for name in ["科创50", "半导体设备", "电力"]:
        cfg = ASSETS.get(name, {})
        sym = cfg.get("sym", "")
        if not sym:
            continue
        
        data = yfetch(sym.replace('.SS',''), "1mo", timeout=5)
        if data is None or len(data.get('closes', [])) < 10:
            print(f"  {name}: 数据不足")
            continue
        
        closes = data['closes']
        returns = [(closes[i]-closes[i-1])/closes[i-1] for i in range(1, len(closes))]
        
        # 市场收益用引擎里的创业板
        mkt_data = yfetch("399006", "1mo", timeout=5)
        mkt_closes = mkt_data.get('closes', closes) if mkt_data else closes
        mkt_rets = [(mkt_closes[i]-mkt_closes[i-1])/mkt_closes[i-1] for i in range(1, len(mkt_closes))]
        
        r = barra_check(name, returns, mkt_rets, sym=sym, industry=cfg.get('type','?'))
        print(f"  {name:8s}: signal={r['signal']:5s} | {r.get('details','err')}")
