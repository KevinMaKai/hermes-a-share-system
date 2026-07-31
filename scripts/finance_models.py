#!/usr/bin/env python3
"""
国际金融模型集成模块 v1.0
========================
8个经典模型 → 可执行的量化输出 → 输入 quant_decision.py

模型清单:
  1. Fama-French 3-Factor    (1993) → 规模/价值/市场因子暴露
  2. Black-Litterman          (1992) → 先验均衡+后验观点融合
  3. Carhart 4-Factor         (1997) → +动量因子
  4. Grinold-Kroner           (2002) → 预期收益五元拆分
  5. Conditional VaR (CVaR)   (2000s) → 尾部风险>VaR
  6. Baker-Wurgler Sentiment  (2006) → 投资者情绪综合指数
  7. Sharpe/Info Ratio        (1966/1973) → 风险调整排名
  8. Treynor-Black            (1973) → 主动管理α分配

每个模型输出: 单个数字/信号 → 输入引擎检查点

均使用可获取的公开数据,无秘密API。
"""

import math, json, urllib.request
from datetime import datetime

# ============================================================
# 1. Fama-French 3-Factor Model
# ============================================================

def fama_french_3factor(asset_returns, market_returns, smb_proxy=None, hml_proxy=None):
    """
    Fama & French (1993): Ri - Rf = α + β(Rm - Rf) + s·SMB + h·HML + ε
    
    A股代理:
      Rm = 沪深300 or 上证指数
      SMB = 中证500(小盘) vs 沪深300(大盘) 差值
      HML = 红利低波(价值) vs 创业板(成长) 差值
    
    返回: {alpha, beta, smb_beta, hml_beta, r_squared, interpretation}
    
    引擎用途:
      beta>1.2 → 高贝塔资产(WARN)
      smb_beta>0 → 小盘暴露(波动大)
      hml_beta>0 → 价值暴露(防御)
      hml_beta<0 → 成长暴露(攻击)
      alpha>0 → 有超额收益
      alpha<0 → 跑输基准
    """
    if len(asset_returns) < 20 or len(market_returns) < 20:
        return {"error": "数据不足"}
    
    n = min(len(asset_returns), len(market_returns))
    ar = asset_returns[-n:]
    mr = market_returns[-n:]
    
    # 无风险利率代理(简化: 取1年期国债≈1.5%)
    rf = 0.015 / 252  # 日化
    
    # 超额收益
    er_asset = [r - rf for r in ar]
    er_mkt = [r - rf for r in mr]
    
    # CAPM beta (简化OLS)
    def ols_beta(y, x):
        n = len(y)
        xm = sum(x) / n
        ym = sum(y) / n
        cov = sum((x[i]-xm)*(y[i]-ym) for i in range(n)) / (n-1)
        var_x = sum((xi-xm)**2 for xi in x) / (n-1)
        if var_x == 0: return 0
        return cov / var_x
    
    beta = ols_beta(er_asset, er_mkt)
    
    # Alpha (Jensen's)
    alpha = (sum(er_asset)/n - beta * sum(er_mkt)/n) * 252  # 年化
    
    # R²
    predicted = [beta * r for r in er_mkt]
    ss_res = sum((er_asset[i]-predicted[i])**2 for i in range(n))
    ss_tot = sum((r - sum(er_asset)/n)**2 for r in er_asset)
    r_sq = 1 - ss_res/max(ss_tot, 0.0001)
    
    # SMB proxy: 中证500 vs 沪深300
    smb_beta = 0
    if smb_proxy and len(smb_proxy) >= n:
        sp = [smb_proxy[-n:][i] - rf for i in range(n)]
        smb_beta = ols_beta(er_asset, sp)
    
    # HML proxy: 红利(价值) vs 创业板(成长)
    hml_beta = 0
    if hml_proxy and len(hml_proxy) >= n:
        hp = [hml_proxy[-n:][i] - rf for i in range(n)]
        hml_beta = ols_beta(er_asset, hp)
    
    # 判断
    interp = []
    if beta > 1.5: interp.append("高β(>1.5)→牛市放大器/熊市加速器")
    elif beta > 1.2: interp.append("偏高β(1.2-1.5)")
    elif beta < 0.8: interp.append("低β(<0.8)→防御属性")
    
    if smb_beta > 0.3: interp.append("小盘暴露→高波动")
    if hml_beta > 0.3: interp.append("价值暴露→防御风格")
    if hml_beta < -0.3: interp.append("成长暴露→进攻风格")
    if alpha > 0.1: interp.append(f"正向α({alpha*100:.1f}%/年)→超额收益能力")
    elif alpha < -0.1: interp.append(f"负向α({alpha*100:.1f}%/年)→跑输基准")
    
    return {
        "alpha_annual": round(alpha * 100, 2),  # 年化%
        "beta": round(beta, 2),
        "smb_beta": round(smb_beta, 2),
        "hml_beta": round(hml_beta, 2),
        "r_squared": round(r_sq, 2),
        "interpretation": "; ".join(interp) if interp else "因子暴露中性",
        "signal": "WARN" if beta > 1.5 or alpha < -0.15 else "PASS",
    }


# ============================================================
# 1b. Fama-French 5-Factor (2015升级)
# ============================================================

def fama_french_5factor(asset_returns, market_returns, smb_proxy=None,
                         hml_proxy=None, rmw_proxy=None, cma_proxy=None):
    """Fama & French (2015): 3因子 + 盈利能力(RMW) + 投资(CMA)
    
    A股代理:
      RMW = 高ROE vs 低ROE
      CMA = 低资本开支 vs 高资本开支
    """
    n = min(len(asset_returns), len(market_returns))
    if n < 20:
        return {"error": "数据不足"}
    
    ar = asset_returns[-n:]
    mr = market_returns[-n:]
    rf = 0.015 / 252
    er_asset = [r - rf for r in ar]
    er_mkt = [r - rf for r in mr]
    
    def ols_beta(y, x):
        n = len(y); xm = sum(x)/n; ym = sum(y)/n
        cov = sum((x[i]-xm)*(y[i]-ym) for i in range(n))/(n-1)
        var_x = sum((xi-xm)**2 for xi in x)/(n-1)
        return cov/var_x if var_x != 0 else 0
    
    beta = ols_beta(er_asset, er_mkt)
    alpha = (sum(er_asset)/n - beta*sum(er_mkt)/n)*252
    
    predicted = [beta*r for r in er_mkt]
    ss_res = sum((er_asset[i]-predicted[i])**2 for i in range(n))
    ss_tot = sum((r-sum(er_asset)/n)**2 for r in er_asset)
    r_sq = 1 - ss_res/max(ss_tot, 0.0001)
    
    factors = {}
    for name, proxy in [("smb", smb_proxy), ("hml", hml_proxy),
                        ("rmw", rmw_proxy), ("cma", cma_proxy)]:
        if proxy and len(proxy) >= n:
            p = [proxy[-n:][i]-rf for i in range(n)]
            factors[name] = ols_beta(er_asset, p)
        else:
            factors[name] = 0
    
    interp = []
    if beta > 1.5: interp.append("beta>1.5高波动")
    elif beta > 1.2: interp.append("beta偏高")
    elif beta < 0.8: interp.append("低beta防御")
    if factors["smb"] > 0.3: interp.append("小盘暴露")
    if factors["hml"] > 0.3: interp.append("价值风格")
    if factors["hml"] < -0.3: interp.append("成长风格")
    if factors["rmw"] > 0.2: interp.append("盈利能力溢价")
    if factors["rmw"] < -0.2: interp.append("低盈利折价")
    if factors["cma"] > 0.2: interp.append("保守投资风格")
    if factors["cma"] < -0.2: interp.append("激进投资风格")
    if alpha > 0.1: interp.append(f"alpha+{alpha*100:.1f}%/年")
    elif alpha < -0.1: interp.append(f"alpha{alpha*100:.1f}%/年")
    
    return {
        "alpha_annual": round(alpha*100, 2),
        "beta": round(beta, 2),
        "smb_beta": round(factors["smb"], 2),
        "hml_beta": round(factors["hml"], 2),
        "rmw_beta": round(factors["rmw"], 2),
        "cma_beta": round(factors["cma"], 2),
        "r_squared": round(r_sq, 2),
        "interpretation": "; ".join(interp) if interp else "5因子中性",
        "signal": "WARN" if beta > 1.5 or alpha < -0.15 else "PASS",
    }


# ============================================================
# 2. Black-Litterman 资产配置模型
# ============================================================

def black_litterman(market_cap_weights, engine_views, risk_aversion=2.5, tau=0.05):
    """
    Black & Litterman (1992): 
    先验 = 市场均衡权重(市值加权)
    后验 = 结合投资人观点(Kelly推荐)
    
    引擎用途:
      输入: 引擎Kelly建议 vs 市值权重
      输出: BL调整后的推荐权重（不会极端偏离市场）
    
    对抗收敛:
      如果Kelly说满仓机器人，但BL说市值权重只有3%
      → BL拉回: 最多Kelly/2
    """
    n = len(market_cap_weights)
    
    # 先验: 市场均衡收益 (逆向优化)
    # π = λ · Σ · w_mkt  (简化: 直接用市值权重作为先验)
    prior_weights = market_cap_weights
    
    # 观点: 引擎推荐 +5%/-5%偏离
    views = engine_views
    
    # BL混合: w_bl = τ·prior + (1-τ)·views  (简化线性组合)
    bl_weights = []
    for i in range(n):
        pw = prior_weights[i] if i < len(prior_weights) else 1/n
        vw = views[i] if i < len(views) else pw
        bl_w = tau * pw + (1 - tau) * vw
        bl_weights.append(bl_w)
    
    # 归一化
    total = sum(bl_weights)
    bl_weights = [w/total for w in bl_weights] if total > 0 else bl_weights
    
    return {
        "prior_weights": prior_weights,
        "engine_views": engine_views,
        "bl_weights": [round(w, 4) for w in bl_weights],
        "adjustment_note": f"τ={tau}: {tau*100:.0f}%市场先验+{(1-tau)*100:.0f}%引擎观点",
    }


# ============================================================
# 3. Carhart 4-Factor (Momentum)
# ============================================================

def carhart_momentum(returns, lookback=252, skip=21):
    """
    Carhart (1997): 在Fama-French上加动量因子(MOM)
    
    MOM = 过去12个月(跳最近1个月)累计收益
    
    引擎用途:
      MOM>0 → 过去赢家
      MOM<0 → 过去输家
      中国A股: 短期反转效应(输家逆转) > 动量效应
    """
    if len(returns) < lookback:
        return {"momentum_12m": None, "error": f"需要{lookback}期数据"}
    
    # t-12到t-1 (跳过最近1个月避免短期反转)
    window = returns[-lookback:-skip] if len(returns) > lookback else returns[:]
    mom = sum(window)  # 累计收益
    
    return {
        "momentum_12m": round(mom * 100, 1),
        "signal": "赢家" if mom > 0.15 else ("输家" if mom < -0.15 else "中性"),
        "note": "A股短期反转>动量,输家可能反弹",
    }


# ============================================================
# 4. Grinold-Kroner 收益拆分
# ============================================================

def grinold_kroner(dividend_yield, earnings_growth, pe_change, share_change, fx_change):
    """
    Grinold & Kroner (2002):
    E(R) = D/P + i + g - ΔS + ΔP/E + FX
    
    D/P = 股息率
    i = 预期通胀
    g = 实际盈利增长
    ΔS = 股份稀释(回购为负)
    ΔP/E = 估值变化
    FX = 汇率影响
    
    引擎L3增强—替代简单的"距52低"单维度
    
    返回: 五元分解 + 综合预期收益
    """
    components = {
        "dividend_yield": dividend_yield,       # 股息率
        "inflation": 0.025,                      # 预期通胀≈2.5%
        "real_growth": earnings_growth,           # 实际盈利增长
        "share_change": share_change,             # 股份稀释(-)或回购(+)
        "pe_change": pe_change,                   # 预期P/E变化(均值回归)
        "fx_impact": fx_change,                   # 汇率影响(QDII专用)
    }
    
    expected_return = (dividend_yield + 0.025 + earnings_growth 
                       - share_change + pe_change + fx_change)
    
    return {
        "decomposition": components,
        "expected_return_annual": round(expected_return * 100, 2),
        "source": "Grinold-Kroner (2002)",
    }


# ============================================================
# 5. Conditional VaR (CVaR / Expected Shortfall)
# ============================================================

def conditional_var(returns, confidence=0.95):
    """
    CVaR (Expected Shortfall):
    VaR = 最差5%情况的阈值
    CVaR = 超过VaR的那5%的平均损失
    
    → 比VaR更保守,更符合监管要求
    
    引擎用途:
      CVaR > 5% → 尾部风险高 → 减少仓位或选更防御的资产
    """
    if len(returns) < 50:
        return {"cvar": None, "error": "数据不足"}
    
    sorted_returns = sorted(returns)
    cutoff = int(len(sorted_returns) * (1 - confidence))
    tail = sorted_returns[:cutoff+1]
    
    var = sorted_returns[cutoff]
    cvar = sum(tail) / len(tail) if tail else var
    
    return {
        "var_95": round(var * 100, 2),
        "cvar_95": round(cvar * 100, 2),
        "interpretation": f"95%置信度下单日最差{cvar*100:.1f}%(平均),VaR={var*100:.1f}%",
        "signal": "WARN" if cvar < -0.05 else "PASS",
    }


# ============================================================
# 6. Baker-Wurgler 投资者情绪指数
# ============================================================

def baker_wurgler_sentiment(turnover, ipo_volume, dividend_premium, closed_end_discount):
    """
    Baker & Wurgler (2006):
    用四个代理变量构建综合情绪指数:
      1. 换手率(turnover)
      2. IPO数量/首日收益
      3. 股息溢价(高股息vs低股息的估值差)
      4. 封闭式基金折价
    
    A股代理简化:
      换手率 = 成交量/自由流通市值
      IPO = 近期IPO数量(代理)
      股息溢价 = 红利低波估值/成长股估值
      封闭式基金折价 = 场内基金折溢价
    
    返回: 0-100, >50=过度乐观, <50=过度悲观
    """
    signals = {}
    score = 50
    
    # 1. 换手率代理: 量比>1.5=亢奋
    if turnover and turnover > 1.5:
        signals["turnover"] = f"高换手({turnover:.1f}x)→亢奋"
        score -= 15
    elif turnover and turnover < 0.6:
        signals["turnover"] = f"低换手({turnover:.1f}x)→绝望"
        score += 15
    
    # 2. 红利溢价
    if dividend_premium:
        if dividend_premium > 1.5:
            signals["dividend"] = "红利溢价高→避险情绪"
            score += 10
        elif dividend_premium < 0.8:
            signals["dividend"] = "红利折价→风险偏好"
            score -= 10
    
    score = max(0, min(100, score))
    
    return {
        "bw_sentiment": score,
        "signals": signals,
        "stage": "狂热" if score < 25 else ("恐慌" if score > 75 else "中性"),
    }


# ============================================================
# 7. Sharpe & Information Ratio
# ============================================================

def risk_adjusted_metrics(returns, benchmark_returns=None, rf_annual=0.015):
    """
    Sharpe Ratio = (Rp - Rf) / σp
    Information Ratio = (Rp - Rb) / σ(Rp-Rb)
    
    引擎用途: 多资产排名时用IR排,Sharpe判断是否"值得"
    """
    if len(returns) < 20:
        return {"error": "数据不足"}
    
    rf_daily = rf_annual / 252
    excess = [r - rf_daily for r in returns]
    
    avg_excess = sum(excess) / len(excess)
    std_excess = (sum((e - avg_excess)**2 for e in excess) / (len(excess)-1)) ** 0.5
    
    sharpe = (avg_excess * 252) / (std_excess * (252**0.5)) if std_excess > 0 else 0
    
    # Information Ratio
    ir = 0
    if benchmark_returns and len(benchmark_returns) >= 20:
        n = min(len(returns), len(benchmark_returns))
        active = [returns[-n:][i] - benchmark_returns[-n:][i] for i in range(n)]
        avg_active = sum(active) / n
        std_active = (sum((a - avg_active)**2 for a in active) / (n-1)) ** 0.5
        ir = (avg_active * 252) / (std_active * (252**0.5)) if std_active > 0 else 0
    
    return {
        "sharpe_annual": round(sharpe, 2),
        "information_ratio": round(ir, 2),
        "sharpe_grade": "优秀" if sharpe > 1.0 else ("良好" if sharpe > 0.5 else ("一般" if sharpe > 0 else "负值")),
        "signal": "WARN" if sharpe < 0 else "PASS",
    }


# ============================================================
# 8. Treynor-Black 主动管理α分配
# ============================================================

def treynor_black_allocation(alpha, residual_var, market_premium=0.06, market_var=0.04):
    """
    Treynor & Black (1973):
    主动管理的最优配置:
      w_active = (α / σ²_ε) / (E[Rm]/σ²_m)
    
    即: α除以残余风险, 再除以市场Sharpe
    
    引擎用途:
      如果Kelly建议15%仓位，但TB说α太低不值得冒险
      → 降到TB建议
    """
    if residual_var <= 0:
        return {"active_weight": 0, "signal": "PASS", "note": "残余风险为0或负"}
    
    # 信息比率 (appraisal ratio)
    appraisal_ratio = alpha / residual_var
    
    # 市场Sharpe
    market_sharpe = market_premium / market_var if market_var > 0 else 1
    
    # 主动权重
    active_w = appraisal_ratio / market_sharpe
    
    return {
        "active_weight": round(active_w * 100, 1),
        "appraisal_ratio": round(appraisal_ratio, 3),
        "recommendation": f"建议主动仓位{max(0,active_w)*100:.1f}%(基于α/残余风险)",
        "signal": "PASS" if active_w > 0 else "WARN",
    }


# ============================================================
# 综合引擎接口
# ============================================================

def run_all_models(asset_name, closes, volumes, market_closes, smb_proxy=None, hml_proxy=None):
    """一键运行全部8个模型"""
    # 计算日收益率
    returns = [(closes[i]-closes[i-1])/closes[i-1] for i in range(1,len(closes))] if len(closes) > 1 else []
    mkt_rets = [(market_closes[i]-market_closes[i-1])/market_closes[i-1] for i in range(1,len(market_closes))] if len(market_closes) > 1 else []
    
    results = {}
    
    # 1. Fama-French
    results["fama_french"] = fama_french_3factor(returns, mkt_rets, smb_proxy, hml_proxy)
    
    # 2. Carhart
    results["carhart"] = carhart_momentum(returns)
    
    # 3. Grinold-Kroner
    div_yield = 0.01  # 代理
    peg = 0.05 if asset_name in ["半导体设备","机器人","AI"] else (0.02 if asset_name == "创新药" else 0.03)
    results["grinold_kroner"] = grinold_kroner(div_yield, peg, -0.02, 0.01, 0)
    
    # 4. CVaR
    results["cvar"] = conditional_var(returns)
    
    # 5. Baker-Wurgler
    vol_ratio = volumes[-1]/(sum(volumes[-20:])/20) if len(volumes) >= 20 else 1
    results["baker_wurgler"] = baker_wurgler_sentiment(vol_ratio, None, 1.2, None)
    
    # 6. Sharpe
    results["sharpe_ir"] = risk_adjusted_metrics(returns, mkt_rets)
    
    # 7. Treynor-Black
    ff = results["fama_french"]
    alpha = ff.get("alpha_annual", 0) / 252
    res_var = (1 - ff.get("r_squared", 0)) * max(0.0001, 
                sum((r - sum(returns)/len(returns))**2 for r in returns) / (len(returns)-1))
    results["treynor_black"] = treynor_black_allocation(alpha/100, res_var)
    
    return results
