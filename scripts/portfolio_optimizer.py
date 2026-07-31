#!/usr/bin/env python3
"""
组合优化器 v1.0
===============
输出: ① 有效前沿 ② 最优配置比例 ③ 风险预算分配

基于当前持仓: 红利(5000) + 创新药(5000, -7.3%) + 恒生科技(1000) + 机器人(200) + 黄金(11300) + 现金(15000)
观察列表: 半导体设备, 科创50, 稀有金属, 云计算, A50
"""

import urllib.request, json, math, sys, random
from datetime import datetime

HEADERS = {"User-Agent": "Mozilla/5.0"}

HOLDINGS = {
    "红利低波": {"symbol": "sh931009", "amount": 5000, "type": "防御", "cost_basis": 1.0},
    "创新药":   {"symbol": "sh515120", "amount": 5000, "type": "进攻", "cost_basis": 0.909, "current_pnl": -0.073},
    "恒生科技": {"symbol": "sh513180", "amount": 1000, "type": "QDII", "cost_basis": 1.0},
    "机器人":   {"symbol": "sz159770", "amount": 200,  "type": "进攻", "cost_basis": 1.0},
    "黄金":     {"symbol": "GC=F",    "amount": 11300, "type": "商品"},
    "现金":     {"symbol": None,       "amount": 15000, "type": "现金"},
}

WATCHLIST = {
    "半导体设备": "sz159516",
    "科创50":    "sh000688",
    "稀有金属":   "sh562800",
    "云计算":    "sh516510",
    "A50":       "sh000016",
}

TOTAL = sum(h['amount'] for h in HOLDINGS.values())
CASH = HOLDINGS['现金']['amount']


def fetch_all_returns():
    """获取所有资产的周收益序列"""
    data = {}
    
    def get_kline(sym):
        if sym in ['GC=F']:
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=2y&interval=1wk"
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=8) as r:
                d = json.loads(r.read())
            closes = [x for x in d['chart']['result'][0]['indicators']['quote'][0]['close'] if x is not None]
            return closes
        else:
            prefix = 'sh' if sym.startswith('sh') else 'sz'
            code = sym[2:]
            url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={prefix}{code},week,,,104,qfq"
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=8) as r:
                d = json.loads(r.read())
            kl = d.get('data',{}).get(f'{prefix}{code}',{}).get('week',[]) or \
                 d.get('data',{}).get(f'{prefix}{code}',{}).get('qfqweek',[])
            return [float(k[2]) for k in kl if isinstance(k, list) and len(k) > 2]
    
    for name, info in {**{k: v['symbol'] for k, v in HOLDINGS.items() if v['symbol']}, **WATCHLIST}.items():
        sym = info
        try:
            closes = get_kline(sym)
            if len(closes) >= 20:
                rets = [(closes[i]-closes[i-1])/closes[i-1] for i in range(1,len(closes))]
                data[name] = {'returns': rets, 'n': len(rets)}
        except:
            pass
    
    return data


def efficient_frontier(data, n_portfolios=5000):
    """
    有效前沿 — Markowitz均值方差优化
    随机生成N个组合，找风险调整最优
    """
    names = list(data.keys())
    n = len(names)
    if n < 2:
        return None
    
    # 对齐时间
    min_len = min(data[name]['n'] for name in names)
    rets = {name: data[name]['returns'][-min_len:] for name in names}
    
    mean_rets = [sum(rets[name])/len(rets[name]) for name in names]
    vols = []
    for name in names:
        r = rets[name]
        m = mean_rets[names.index(name)]
        v = (sum((x-m)**2 for x in r)/(len(r)-1))**0.5 if len(r)>1 else 0
        vols.append(v)
    
    # 协方差矩阵
    cov = [[0]*n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            ri, rj = rets[names[i]], rets[names[j]]
            mi, mj = mean_rets[i], mean_rets[j]
            if len(ri) == len(rj) and len(ri) > 1:
                cov[i][j] = sum((ri[k]-mi)*(rj[k]-mj) for k in range(len(ri))) / (len(ri)-1)
    
    # 随机组合
    portfolios = []
    for _ in range(n_portfolios):
        w = [abs(x) for x in [1.0/n + (0.5-random.random()) for _ in range(n)]]
        if sum(w) == 0: continue
        w = [x/sum(w) for x in w]
        
        port_ret = sum(w[i]*mean_rets[i]*52 for i in range(n))
        port_vol = math.sqrt(sum(w[i]*w[j]*cov[i][j]*52 for i in range(n) for j in range(n)))
        sharpe = (port_ret - 0.025) / max(port_vol, 0.001)
        
        portfolios.append({
            'weights': dict(zip(names, w)),
            'return': port_ret,
            'vol': port_vol,
            'sharpe': sharpe,
        })
    
    portfolios.sort(key=lambda x: x['sharpe'], reverse=True)
    return {
        'max_sharpe': portfolios[0],
        'min_vol': min(portfolios, key=lambda x: x['vol']),
        'frontier': portfolios[:100],
        'names': names,
        'mean_rets': dict(zip(names, [r*52*100 for r in mean_rets])),
        'vols': dict(zip(names, [v*(52**0.5)*100 for v in vols])),
    }


def optimal_allocation(eff):
    """
    最优配置比例 — 组合优化
    当前持仓权重 + 有效前沿最优权重 → 调整建议
    """
    if not eff:
        return None
    
    max_s = eff['max_sharpe']
    
    print(f"\n{'='*60}")
    print(f"  📊 最优配置(最大Sharpe) vs 当前配置")
    print(f"{'='*60}")
    print(f"{'资产':12s} {'当前权重':>7s} {'最优权重':>7s} {'差异':>7s} {'年化收益':>8s} {'年化波动':>8s}")
    print("-" * 60)
    
    adjustments = {}
    for name in eff['names']:
        curr = HOLDINGS.get(name, {}).get('amount', 0) / TOTAL * 100
        optimal = max_s['weights'].get(name, 0) * 100
        diff = optimal - curr
        ret = eff['mean_rets'].get(name, 0)
        vol = eff['vols'].get(name, 0)
        
        icon = "🟢" if diff > 2 else ("🔴" if diff < -2 else "⚪")
        print(f"  {icon} {name:10s} {curr:6.1f}% {optimal:6.1f}% {diff:+6.1f}% {ret:+7.1f}% {vol:7.1f}%")
        adjustments[name] = {'current_pct': round(curr,1), 'optimal_pct': round(optimal,1), 'diff_pct': round(diff,1)}
    
    print(f"\n  📈 最优组合: 年化收益 {max_s['return']*100:.1f}% 波动 {max_s['vol']*100:.1f}% Sharpe {max_s['sharpe']:.2f}")
    
    return adjustments


def risk_budget(adjustments, data):
    """
    风险预算: 每个资产贡献了多少总风险
    用当前持仓计算
    """
    print(f"\n{'='*60}")
    print(f"  🛡️ 风险预算分解 (当前组合)")
    print(f"{'='*60}")
    
    names = [n for n in data if n in HOLDINGS]
    if len(names) < 2:
        print("  数据不足")
        return
    
    min_len = min(data[n]['n'] for n in names)
    rets_mat = [[data[n]['returns'][i] for n in names] for i in range(-min_len, 0)]
    n = len(names)
    
    # Cov matrix
    cov = [[0]*n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            ri = [r[i] for r in rets_mat]
            rj = [r[j] for r in rets_mat]
            mi = sum(ri)/len(ri)
            mj = sum(rj)/len(rj)
            cov[i][j] = sum((ri[k]-mi)*(rj[k]-mj) for k in range(min_len))/(min_len-1)
    
    weights = [HOLDINGS.get(n,{}).get('amount',0)/TOTAL for n in names]
    port_vol = math.sqrt(sum(weights[i]*weights[j]*cov[i][j]*52 for i in range(n) for j in range(n)))
    
    print(f"{'资产':12s} {'权重':>6s} {'波动率':>7s} {'贡献':>7s} {'占比':>6s}")
    print("-" * 45)
    
    total_rc = 0
    rcs = []
    for i in range(n):
        mc = weights[i] * sum(weights[j] * cov[i][j] * 52 for j in range(n)) / max(port_vol, 0.001)
        rcs.append((names[i], weights[i], mc))
        total_rc += mc
    
    for name, w, rc in sorted(rcs, key=lambda x: x[2], reverse=True):
        pct = rc / total_rc * 100 if total_rc > 0 else 0
        bar = "█" * max(1, round(pct/5))
        print(f"  {name:10s} {w:5.1%} {w*port_vol*100:6.1f}% {rc*100:6.1f}% {pct:5.1f}% {bar}")
    
    print(f"\n  组合年化波动: {port_vol*100:.1f}%")
    if port_vol * 100 > 20:
        print(f"  ⚠️ 超过15%风险预算")
    
    # Check if gold is providing real diversification
    gold_name = [n for n in names if '黄金' in n]
    if gold_name:
        gold_idx = names.index(gold_name[0])
        gold_corrs = [cov[gold_idx][j]/((cov[gold_idx][gold_idx]*cov[j][j])**0.5) for j in range(n)]
        print(f"\n  🥇 黄金相关性(周):")
        for j, n2 in enumerate(names):
            if n2 != gold_name[0]:
                print(f"     vs {n2:10s}: {gold_corrs[j]:+.2f}")
        if all(abs(c) < 0.4 for c in gold_corrs if not math.isnan(c)):
            print(f"  ✅ 黄金是有效的分散工具")


def run():
    print("=" * 60)
    print("  组合优化器 — 有效前沿 + 风险预算")
    print(f"  日期: {datetime.now():%Y-%m-%d}")
    print(f"  总资产: ¥{TOTAL:,} (持仓¥{sum(h['amount'] for h in HOLDINGS.values() if h['symbol']):,}+现金¥{CASH:,})")
    print("=" * 60)
    
    print("\n⏳ 抓取数据...")
    data = fetch_all_returns()
    print(f"  ✅ {len(data)}个资产, 周频数据")
    
    # 1. 有效前沿
    print(f"\n{'='*60}")
    eff = efficient_frontier(data)
    if eff:
        print(f"  🔺 有效前沿: {len(eff['frontier'])}个模拟组合")
        print(f"  📍 最大Sharpe: {eff['max_sharpe']['sharpe']:.2f}")
        print(f"  📍 最小波动: {eff['min_vol']['vol']*100:.1f}%")
    
    # 2. 最优配置
    adjustments = optimal_allocation(eff)
    
    # 3. 风险预算
    if adjustments:
        risk_budget(adjustments, data)
    
    # 4. 组合约束建议
    print(f"\n{'='*60}")
    print(f"  💡 配置建议")
    print(f"{'='*60}")
    if adjustments:
        overweights = [(n, a['diff_pct']) for n, a in adjustments.items() if a['diff_pct'] < -3]
        underweights = [(n, a['diff_pct']) for n, a in adjustments.items() if a['diff_pct'] > 3]
        
        if overweights:
            print(f"  🔴 超配(建议减持):")
            for n, diff in sorted(overweights, key=lambda x: x[1]):
                print(f"     {n}: 比最优高 {abs(diff):.0f}个百分点")
        
        if underweights:
            print(f"  🟢 低配(建议增持):")
            for n, diff in sorted(underweights, key=lambda x: x[1], reverse=True):
                print(f"     {n}: 比最优低 {diff:.0f}个百分点")
        
        if not overweights and not underweights:
            print(f"  ⚪ 当前配置接近最优")
    
    print(f"\n  ⚠️ 最优配置基于历史数据，不代表未来表现")


if __name__ == "__main__":
    run()
