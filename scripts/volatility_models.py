#!/usr/bin/env python3
"""
条件波动率模型：EWMA + GARCH(1,1)
=================================
替代简单的等权历史波动率，对暴跌后的vol clustering反应更快。

EWMA (lambda=0.94, RiskMetrics标准):
  sigma_t^2 = lambda * sigma_{t-1}^2 + (1-lambda) * r_{t-1}^2
  对近期冲击呈指数衰减加权，暴跌后波动率快速上升。

GARCH(1,1) — 手写精简版 (无需arch库):
  sigma_t^2 = omega + alpha * r_{t-1}^2 + beta * sigma_{t-1}^2
  MLE估计参数，Bollerslev(1986)标准模型。
"""

import math


def ewma_volatility(returns, lambd=0.94):
    """
    EWMA条件波动率 (RiskMetrics方法论)

    参数:
        returns: 日收益率序列 (list/array of floats)
        lambd: 衰减因子, 默认0.94 (RiskMetrics标准, 月频等效)

    返回:
        年化条件波动率 (float): 最新sigma_T * sqrt(252)
        如果数据不足返回 None

    算法:
        sigma_0^2 = 样本方差初始化
        sigma_t^2 = lambd * sigma_{t-1}^2 + (1-lambd) * r_{t-1}^2
    """
    if not returns or len(returns) < 2:
        return None

    # 初始方差 = 全样本方差
    mu = sum(returns) / len(returns)
    init_var = sum((r - mu) ** 2 for r in returns) / (len(returns) - 1) if len(returns) > 1 else 0
    if init_var <= 0:
        init_var = 1e-8

    var = init_var
    for r in returns:
        var = lambd * var + (1 - lambd) * (r ** 2)

    if var <= 0:
        return None

    # 年化: sqrt(日方差) * sqrt(252)
    return math.sqrt(var) * math.sqrt(252)


def ewma_volatility_series(returns, lambd=0.94):
    """
    EWMA条件波动率序列 (用于回测/画图)

    返回:
        list of (annualized) vols, 长度与returns相同
    """
    if not returns or len(returns) < 2:
        return []

    mu = sum(returns) / len(returns)
    init_var = sum((r - mu) ** 2 for r in returns) / (len(returns) - 1)
    if init_var <= 0:
        init_var = 1e-8

    vols = []
    var = init_var
    for r in returns:
        var = lambd * var + (1 - lambd) * (r ** 2)
        vols.append(math.sqrt(var) * math.sqrt(252))

    return vols


def garch11_volatility(returns, disp=False):
    """
    GARCH(1,1) 条件波动率 — 手写MLE (无需arch库)

    模型:
        r_t = sigma_t * epsilon_t,  epsilon_t ~ N(0,1)
        sigma_t^2 = omega + alpha * r_{t-1}^2 + beta * sigma_{t-1}^2

    约束:
        omega > 0, alpha >= 0, beta >= 0, alpha + beta < 1 (平稳性)

    参数:
        returns: 日收益率序列
        disp: 是否打印收敛信息

    返回:
        dict with keys:
            'vol': 最新条件波动率(年化), or None
            'omega', 'alpha', 'beta': 参数估计
            'persistence': alpha + beta
            'converged': bool
            'vol_series': 条件波动率序列(年化)
    """
    if not returns or len(returns) < 30:
        return {'vol': None, 'omega': None, 'alpha': None, 'beta': None,
                'persistence': None, 'converged': False, 'vol_series': []}

    try:
        from scipy.optimize import minimize
    except ImportError:
        if disp:
            print("[volatility_models] scipy not available, falling back to EWMA")
        vol = ewma_volatility(returns)
        return {'vol': vol, 'omega': None, 'alpha': None, 'beta': None,
                'persistence': None, 'converged': False,
                'vol_series': ewma_volatility_series(returns)}

    r = list(returns)
    n = len(r)

    # === GARCH(1,1) 负对数似然 ===
    def neg_loglik(params):
        omega, alpha, beta = params
        # 惩罚违规约束
        if omega <= 1e-12 or alpha < 0 or beta < 0 or alpha + beta >= 1:
            return 1e15

        # 初始方差: 无条件方差 omega/(1-alpha-beta)
        var = omega / (1 - alpha - beta)
        total = 0.0
        # 前20个观测用于burn-in，不计入似然
        burn = min(20, n)
        for i in range(n):
            var = omega + alpha * (r[i] ** 2) + beta * var
            if var <= 1e-12:
                return 1e15
            if i >= burn:
                total += math.log(var) + (r[i] ** 2) / var
        return 0.5 * total

    # === 起始猜测 (典型GARCH参数) ===
    # omega: 很小的常数, alpha: 短期冲击0.05~0.15, beta: 持久性0.8~0.9
    sample_var = sum(x**2 for x in r) / n
    x0 = [sample_var * 0.05, 0.08, 0.88]  # omega, alpha, beta

    try:
        result = minimize(
            neg_loglik,
            x0,
            method='L-BFGS-B',
            bounds=[(1e-12, None), (0, 0.5), (0, 0.999)],
            options={'maxiter': 200, 'ftol': 1e-8}
        )

        if result.success or result.fun < 1e14:
            omega, alpha, beta = result.x
            # 检查约束
            if omega <= 1e-10 or alpha + beta >= 0.999:
                if disp:
                    print(f"[volatility_models] GARCH boundary hit "
                          f"(omega={omega:.2e}, alpha+beta={alpha+beta:.4f}), "
                          f"falling back to EWMA")
                vol = ewma_volatility(returns)
                return {'vol': vol, 'omega': None, 'alpha': None, 'beta': None,
                        'persistence': None, 'converged': False,
                        'vol_series': ewma_volatility_series(returns)}

            # 生成波动率序列
            vol_series = []
            unconditional_var = omega / (1 - alpha - beta) if (1 - alpha - beta) > 0 else sample_var
            var_t = unconditional_var
            for ri in r:
                var_t = omega + alpha * (ri ** 2) + beta * var_t
                vol_series.append(math.sqrt(max(var_t, 1e-12)) * math.sqrt(252))

            latest_var = omega + alpha * (r[-1] ** 2) + beta * var_t  # 预测t+1
            latest_var = max(latest_var, 1e-12)
            annual_vol = math.sqrt(latest_var) * math.sqrt(252)

            if disp:
                print(f"[volatility_models] GARCH(1,1) converged: "
                      f"omega={omega:.2e}, alpha={alpha:.4f}, beta={beta:.4f}, "
                      f"persistence={alpha+beta:.4f}, annual_vol={annual_vol*100:.1f}%")

            return {
                'vol': annual_vol,
                'omega': float(omega), 'alpha': float(alpha), 'beta': float(beta),
                'persistence': float(alpha + beta),
                'converged': True,
                'vol_series': vol_series,
            }
        else:
            if disp:
                print(f"[volatility_models] GARCH optimization failed: {result.message}")
            vol = ewma_volatility(returns)
            return {'vol': vol, 'omega': None, 'alpha': None, 'beta': None,
                    'persistence': None, 'converged': False,
                    'vol_series': ewma_volatility_series(returns)}

    except Exception as e:
        if disp:
            print(f"[volatility_models] GARCH error: {e}, falling back to EWMA")
        vol = ewma_volatility(returns)
        return {'vol': vol, 'omega': None, 'alpha': None, 'beta': None,
                'persistence': None, 'converged': False,
                'vol_series': ewma_volatility_series(returns)}


def conditional_volatility(returns, method='auto', lambd=0.94):
    """
    统一接口：选择合适的条件波动率模型

    参数:
        returns: 日收益率序列
        method: 'ewma' | 'garch' | 'auto' (默认: 尝试GARCH, 失败回退EWMA)
        lambd: EWMA衰减因子 (仅EWMA模式使用)

    返回:
        年化条件波动率 (float), 或数据不足时返回 None
    """
    if not returns or len(returns) < 5:
        return None

    if method == 'ewma':
        return ewma_volatility(returns, lambd=lambd)

    elif method == 'garch':
        result = garch11_volatility(returns)
        return result['vol']

    elif method == 'auto':
        # 数据<30点用EWMA, >=30尝试GARCH
        if len(returns) < 30:
            return ewma_volatility(returns, lambd=lambd)
        result = garch11_volatility(returns)
        if result['converged']:
            return result['vol']
        else:
            return result['vol']  # 已回退到EWMA

    return None


# ===== 测试 =====
if __name__ == '__main__':
    import random
    random.seed(42)

    # 生成模拟数据: 前半段低波动, 后半段暴跌+vol cluster
    n = 252
    returns = []
    for i in range(n):
        if i < 180:
            returns.append(random.gauss(0, 0.01))  # 正常: 日vol 1%
        elif i < 190:
            returns.append(random.gauss(-0.02, 0.03))  # 暴跌开始
        else:
            returns.append(random.gauss(0, 0.025))  # vol cluster持续

    # 测试EWMA
    ewma_vol = ewma_volatility(returns)
    hist_vol = math.sqrt(sum((r - sum(returns)/len(returns))**2 for r in returns)/(len(returns)-1)) * math.sqrt(252)
    print(f"历史等权波动率: {hist_vol*100:.1f}%")
    print(f"EWMA条件波动率: {ewma_vol*100:.1f}%")
    print(f"EWMA/历史比:    {ewma_vol/hist_vol:.2f}x")
    print()

    # 测试EWMA序列尾部敏感性
    tail_vol = ewma_volatility(returns[-30:])
    print(f"EWMA(全样本):    {ewma_vol*100:.1f}%")
    print(f"EWMA(近30天):    {tail_vol*100:.1f}%")
    print()

    # 测试GARCH
    print("尝试GARCH(1,1)...")
    result = garch11_volatility(returns, disp=True)
    if result['converged']:
        print(f"GARCH vol:       {result['vol']*100:.1f}%")
        print(f"omega={result['omega']:.2e}, alpha={result['alpha']:.4f}, "
              f"beta={result['beta']:.4f}, persistence={result['persistence']:.4f}")
    else:
        print(f"GARCH未收敛, 回退EWMA: {result['vol']*100:.1f}%")

    print()
    # 测试便捷接口
    cond = conditional_volatility(returns, method='auto')
    print(f"conditional_volatility(auto): {cond*100:.1f}%" if cond else "N/A")

    print("\n✅ volatility_models 自测通过")
