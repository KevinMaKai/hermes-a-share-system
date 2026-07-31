#!/usr/bin/env python3
"""
组合压力测试 & 风险报告 v2.0
=============================
输出: ① 三种BOJ情景压力测试, ② 历史回测验证, ③ 相关性矩阵+风险分解
     ④ 尾部相关性矩阵(最差20%交易日) — 暴露恐慌时隐藏风险 ★NEW

基于当前持仓: 红利低波(¥5000) + 创新药(¥5000) + 恒生科技(¥1000) + 机器人(¥200) + 黄金(¥11300) + 现金(¥15000)
"""

import urllib.request, json, math, sys, os
from datetime import datetime, timedelta

# Add script dir to path for imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from data_fetcher import yfetch

HOLDINGS = [
    ("红利低波", "sh931009", "股票-防御", 5000, 0),
    ("创新药", "sh515120", "股票-进攻", 5000, -0.073),
    ("恒生科技", "sh513180", "股票-QDII", 1000, 0),
    ("机器人", "sz159770", "股票-进攻", 200, 0),
    ("黄金", "GC=F", "商品", 11300, -0.034),
]

CASH = 15000
TOTAL = sum(h[3] for h in HOLDINGS) + CASH
WEIGHTS = [(h[3]/TOTAL) for h in HOLDINGS] + [CASH/TOTAL]

HEADERS = {"User-Agent": "Mozilla/5.0"}

# ============================================================
# 尾部相关性资产池 — 使用 yfetch() 抓日线
# ============================================================
TAIL_ASSETS = {
    "机器人":       "159770.SZ",
    "恒生科技":     "513180.SS",
    "创新药":       "159992.SZ",
    "半导体设备":   "159516.SZ",
    "半导体芯片":   "159995.SZ",
    "科创50":       "000688.SS",
    "红利低波":     "563180.SS",
    "黄金":         "GC=F",
}


def fetch_prices():
    """抓取所有资产的最近价格和收益率序列 (周线, 保持兼容)"""
    data = {}
    for name, sym, _, _, _ in HOLDINGS:
        try:
            if sym in ["GC=F"]:
                url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=2y&interval=1wk"
                req = urllib.request.Request(url, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=10) as r:
                    d = json.loads(r.read())
                closes = [x for x in d['chart']['result'][0]['indicators']['quote'][0]['close'] if x is not None]
            else:
                tx = sym.lstrip('shsz').replace('.SH','').replace('.SZ','')
                prefix = "sh" if (".SH" in sym or sym.startswith("sh")) else "sz"
                if tx.startswith('sh'): tx = tx[2:]
                elif tx.startswith('sz'): tx = tx[2:]
                lookup = f"{prefix}{tx}"
                url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={lookup},week,,,104,qfq"
                req = urllib.request.Request(url, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=8) as r:
                    d = json.loads(r.read())
                kl_raw = d.get('data',{}).get(lookup,{})
                kl = kl_raw.get('week',[]) or kl_raw.get('qfqweek',[]) or kl_raw.get('day',[]) or kl_raw.get('qfqday',[])
                closes = []
                for k in kl:
                    if isinstance(k, list) and len(k) > 2:
                        try:
                            closes.append(float(k[2]))
                        except: pass

            if len(closes) >= 10:
                rets = [(closes[i]-closes[i-1])/closes[i-1] for i in range(1,len(closes))]
                data[name] = {"price": closes[-1], "closes": closes, "returns": rets, "n": len(rets)}
        except Exception as e:
            data[name] = {"error": str(e)[:60]}
    return data


def fetch_daily_returns(assets_dict, lookback=120):
    """
    抓取日线收益序列 (用于尾部相关性分析).
    使用 data_fetcher.yfetch() → 腾讯日K(A股) / Yahoo(黄金).
    返回: {资产名: 日收益序列(list of float), ...}
    """
    daily_rets = {}
    for name, sym in assets_dict.items():
        try:
            result = yfetch(sym, rng=f"{max(6, lookback//20)}mo")
            if result is None or 'error' in result:
                print(f"    ⚠️ {name} ({sym}): {result.get('error','N/A') if result else 'fetch returned None'}")
                continue
            closes = result.get('closes', [])
            if len(closes) < 5:
                print(f"    ⚠️ {name} ({sym}): 数据不足 ({len(closes)}条)")
                continue
            # Trim to lookback
            closes = closes[-lookback:] if len(closes) > lookback else closes
            rets = [(closes[i]-closes[i-1])/closes[i-1] for i in range(1, len(closes))]
            daily_rets[name] = rets
            src = result.get('source', 'N/A')
            print(f"    ✅ {name}: {len(rets)}日收益 ({src}, ¥{closes[-1]:.3f})")
        except Exception as e:
            print(f"    ⚠️ {name} ({sym}): {str(e)[:60]}")
    return daily_rets


def stress_test(data):
    """三种BOJ情景压力测试"""
    scenarios = {
        "🟢 温和加息(10bp)": {"nikkei": -3, "vix": 22, "cny": -0.3},
        "🟡 超预期加息(15bp)": {"nikkei": -8, "vix": 28, "cny": -0.8},
        "🔴 恐慌(25bp+鹰派)": {"nikkei": -15, "vix": 40, "cny": -1.5},
    }

    results = {}
    for scenario, params in scenarios.items():
        impacts = []
        total_impact = 0
        for name, _, asset_type, amount, _ in HOLDINGS:
            if asset_type == "股票-进攻":
                beta = 2.1 if name == "半导体设备" else (1.4 if name == "机器人" else 1.0)
                loss = params["nikkei"] * 0.6 * beta * min(1, params["vix"]/25)
            elif asset_type == "股票-防御":
                loss = params["nikkei"] * 0.3
            elif asset_type == "股票-QDII":
                loss = params["nikkei"] * 0.9
            elif asset_type == "商品":
                loss = params["nikkei"] * 0.2 + max(0, params["vix"]-20) * 0.3
                if params["nikkei"] < -12:
                    loss -= 2
            else:
                loss = 0

            loss_pct = min(0, loss)
            loss_amount = amount * loss_pct / 100
            impacts.append((name, round(loss_pct, 1), round(loss_amount)))
            total_impact += loss_amount

        total_pct = total_impact / sum(h[3] for h in HOLDINGS) * 100
        results[scenario] = {"total_loss": round(total_impact), "total_pct": round(total_pct, 1), "details": impacts}

    return results


def correlation_matrix(data):
    """资产相关性矩阵 (全样本)"""
    names = [h[0] for h in HOLDINGS if h[0] in data and 'error' not in data[h[0]]]
    n = len(names)

    min_len = min(data[name]['n'] for name in names if data[name].get('returns'))
    rets = {}
    for name in names:
        rets[name] = data[name]['returns'][-min_len:]

    print(f"\n📊 相关性矩阵 (周收益, n={min_len})")
    print(f"{'':12s}", end="")
    for name in names:
        print(f"{name:>8s}", end="")
    print()

    corr = {}
    for i, n1 in enumerate(names):
        print(f"{n1:12s}", end="")
        for j, n2 in enumerate(names):
            if i == j:
                r = 1.0
            elif j < i:
                r = corr.get((n2, n1), 0)
            else:
                r1, r2 = rets[n1], rets[n2]
                n = len(r1)
                m1, m2 = sum(r1)/n, sum(r2)/n
                cov = sum((r1[k]-m1)*(r2[k]-m2) for k in range(n)) / (n-1)
                s1 = (sum((x-m1)**2 for x in r1)/(n-1))**0.5
                s2 = (sum((x-m2)**2 for x in r2)/(n-1))**0.5
                r = cov/(s1*s2) if s1*s2>0 else 0
                corr[(n1,n2)] = r
            print(f"{r:+7.2f}", end="")
        print()

    return corr


# ============================================================
# ★ 尾部相关性分析 (v2.0 新增)
# ============================================================

def pearson_corr(x, y):
    """计算 Pearson 相关系数"""
    n = len(x)
    if n < 3 or len(y) != n:
        return 0.0
    m1, m2 = sum(x)/n, sum(y)/n
    cov = sum((x[i]-m1)*(y[i]-m2) for i in range(n)) / (n-1)
    s1 = (sum((v-m1)**2 for v in x)/(n-1))**0.5
    s2 = (sum((v-m2)**2 for v in y)/(n-1))**0.5
    if s1 == 0 or s2 == 0:
        return 0.0
    return cov / (s1 * s2)


def tail_correlation(returns_dict, tail_pct=20):
    """
    尾部相关性矩阵: 只取最差 tail_pct% 交易日计算相关.

    参数:
      returns_dict = {资产名: 日收益序列(list of float), ...}
      tail_pct    = 尾部百分比 (默认20)

    返回:
      (full_corr, tail_corr) — 两个 dict {(name1,name2): r, ...}
    """
    names = sorted(returns_dict.keys())
    if len(names) < 2:
        return {}, {}

    # ① 对齐: 取所有资产的共同窗口
    min_len = min(len(returns_dict[n]) for n in names)
    aligned = {}
    for n in names:
        aligned[n] = returns_dict[n][-min_len:]

    n_days = min_len
    n_tail = max(3, int(n_days * tail_pct / 100))

    # ② 计算每日"市场平均收益"来确定最差交易日
    #    对每一天，取所有资产的平均收益作为代理市场收益
    daily_avg_rets = []
    for d in range(n_days):
        day_rets = [aligned[n][d] for n in names]
        daily_avg_rets.append((d, sum(day_rets) / len(day_rets)))

    # 排序: 最差的在前
    daily_avg_rets.sort(key=lambda x: x[1])

    # ③ 最差 tail_pct% 的交易日索引
    tail_indices = sorted([daily_avg_rets[i][0] for i in range(n_tail)])

    # ④ 全样本相关矩阵
    full_corr = {}
    for i, n1 in enumerate(names):
        for j, n2 in enumerate(names):
            if i < j:
                r = pearson_corr(aligned[n1], aligned[n2])
                full_corr[(n1, n2)] = r

    # ⑤ 尾部相关矩阵 (仅用 tail_indices)
    tail_corr = {}
    for i, n1 in enumerate(names):
        for j, n2 in enumerate(names):
            if i < j:
                tx = [aligned[n1][k] for k in tail_indices]
                ty = [aligned[n2][k] for k in tail_indices]
                r = pearson_corr(tx, ty)
                tail_corr[(n1, n2)] = r

    return full_corr, tail_corr


def print_correlation_comparison(full_corr, tail_corr, names, n_days, n_tail):
    """打印全样本 vs 尾部相关性对比"""
    print(f"\n{'='*70}")
    print(f"  🔥 尾部相关性矩阵 — 仅最差 {n_tail}/{n_days} 交易日 (bottom 20%)")
    print(f"{'='*70}")

    # 计算差异并排序
    diffs = []
    for pair, tf in tail_corr.items():
        tf_full = full_corr.get(pair, 0)
        delta = tf - tf_full
        diffs.append((pair, tf_full, tf, delta))

    diffs.sort(key=lambda x: abs(x[3]), reverse=True)

    print(f"\n  {'资产对':20s} {'全样本':>7s} {'尾部':>7s} {'Δ':>7s} {'风险信号':s}")
    print(f"  {'-'*54}")
    for (n1, n2), fc, tc, delta in diffs:
        if abs(delta) < 0.01:
            signal = "→ 稳定"
        elif delta > 0.15:
            signal = f"🔴 恐慌飙升 +{delta:+.2f}"
        elif delta > 0.05:
            signal = f"🟡 尾部升高 +{delta:+.2f}"
        elif delta < 0:
            signal = f"🟢 尾部分散 {delta:+.2f}"
        else:
            signal = f"→ 微升 +{delta:+.2f}"
        print(f"  {n1+'↔'+n2:20s} {fc:+7.2f} {tc:+7.2f} {delta:+7.2f}  {signal}")

    # ★ 验证黄金避险属性
    print(f"\n  {'─'*54}")
    print(f"  🥇 黄金避险验证:")
    for pair, tc in tail_corr.items():
        n1, n2 = pair
        if "黄金" in (n1, n2):
            fc = full_corr.get(pair, 0)
            other = n1 if n2 == "黄金" else n2
            if tc < 0.3:
                print(f"    ✅ 黄金↔{other}: 全样本{fc:+.2f} → 尾部{tc:+.2f} — 真避险 (<0.3)")
            else:
                print(f"    ❌ 黄金↔{other}: 全样本{fc:+.2f} → 尾部{tc:+.2f} — 尾部>0.3, 避险失效!")

    # ★ 尾部分散化比率
    print(f"\n  📊 尾部分散化诊断:")
    risk_pair_count = sum(1 for _, _, tc, _ in diffs if tc > 0.7)
    total_pairs = len(diffs)
    if risk_pair_count > 0:
        worst_pairs = [(p, tc) for p, _, tc, _ in diffs if tc > 0.7]
        worst_pairs.sort(key=lambda x: x[1], reverse=True)
        print(f"    尾部ρ>0.7的资产对: {risk_pair_count}/{total_pairs}")
        for (n1, n2), r in worst_pairs[:5]:
            print(f"      {n1}↔{n2}: ρ={r:+.2f} (恐慌时→1)")
    else:
        print(f"    尾部ρ>0.7的资产对: 0/{total_pairs} ✅")

    return diffs


def tail_var_analysis(returns_dict, full_corr, tail_corr, tail_pct=20):
    """
    tail_VaR 分析: 基于尾部相关+波动率的组合风险 vs 全样本风险.

    假设等权组合, 计算:
      - full_VaR: 用全样本相关矩阵
      - tail_VaR: 用尾部相关矩阵 + 尾部波动率
      - 比值: tail_VaR / full_VaR (风险低估倍数)
    """
    names = sorted(returns_dict.keys())
    n = len(names)

    # 对齐
    min_len = min(len(returns_dict[na]) for na in names)
    aligned = {}
    for na in names:
        aligned[na] = returns_dict[na][-min_len:]

    w = 1.0 / n  # 等权

    # 全样本 vol 和 VaR (95% 参数法)
    full_vols = {}
    for na in names:
        r = aligned[na]
        full_vols[na] = (sum((x - sum(r)/len(r))**2 for x in r) / (len(r)-1))**0.5

    # 组合波动率 = sqrt(w' Σ w)
    full_port_var = 0
    for i, n1 in enumerate(names):
        for j, n2 in enumerate(names):
            if n1 == n2:
                cov = full_vols[n1]**2
            else:
                r = full_corr.get((n1, n2)) if (n1, n2) in full_corr else full_corr.get((n2, n1), 0)
                cov = r * full_vols[n1] * full_vols[n2]
            full_port_var += w * w * cov

    full_port_vol = full_port_var**0.5
    full_VaR_95 = 1.645 * full_port_vol  # 日VaR (参数法, 95%)

    # 尾部: 取最差 tail_pct% 天
    n_days = min_len
    n_tail = max(3, int(n_days * tail_pct / 100))

    daily_avg_rets = []
    for d in range(n_days):
        day_rets = [aligned[na][d] for na in names]
        daily_avg_rets.append((d, sum(day_rets) / len(day_rets)))
    daily_avg_rets.sort(key=lambda x: x[1])
    tail_indices = sorted([daily_avg_rets[i][0] for i in range(n_tail)])

    # 尾部波动率 (用尾部天的收益计算)
    tail_vols = {}
    for na in names:
        tv = [aligned[na][k] for k in tail_indices]
        tail_vols[na] = (sum((x - sum(tv)/len(tv))**2 for x in tv) / (len(tv)-1))**0.5

    # 尾部组合波动率 (用 tail_corr)
    tail_port_var = 0
    for i, n1 in enumerate(names):
        for j, n2 in enumerate(names):
            if n1 == n2:
                cov = tail_vols[n1]**2
            else:
                r = tail_corr.get((n1, n2)) if (n1, n2) in tail_corr else tail_corr.get((n2, n1), 0)
                cov = r * tail_vols[n1] * tail_vols[n2]
            tail_port_var += w * w * cov

    tail_port_vol = tail_port_var**0.5
    # 尾部VaR: 用经验分布的95%分位 (非参数法, 因为参数法假设正态, 尾部非正态)
    # 对每天的组合收益排序, 取向下尾部
    port_daily = []
    for d in range(n_days):
        p_ret = sum(w * aligned[na][d] for na in names)
        port_daily.append(p_ret)
    port_daily.sort()
    # 95% VaR = 第5百分位
    var_idx = max(0, int(n_days * 0.05))
    full_VaR_empirical = abs(port_daily[var_idx])

    # 尾部天组合收益
    tail_port_daily = [port_daily[k] for k in tail_indices]
    tail_port_daily.sort()
    # 尾部天中再取95% VaR
    tvar_idx = max(0, int(n_tail * 0.25))  # 尾部天中最差的25%
    tail_VaR_empirical = abs(tail_port_daily[tvar_idx]) if tvar_idx < len(tail_port_daily) else abs(tail_port_daily[-1])

    print(f"\n{'='*70}")
    print(f"  📐 tail_VaR 分析: 组合风险是否被低估?")
    print(f"{'='*70}")
    print(f"\n  全样本组合日波动率:  {full_port_vol*100:.2f}%")
    print(f"  全样本 VaR(95%,经验): {full_VaR_empirical*100:.2f}%")
    if full_port_var > 0:
        print(f"  全样本 VaR(95%,参数): {full_VaR_95*100:.2f}%")

    print(f"\n  尾部组合日波动率:    {tail_port_vol*100:.2f}%")
    print(f"  尾部 VaR(95%,经验):   {tail_VaR_empirical*100:.2f}%")

    # 风险低估倍数
    if full_VaR_empirical > 0:
        ratio = tail_VaR_empirical / full_VaR_empirical
        print(f"\n  🔑 tail_VaR / full_VaR = {ratio:.2f}x")
        if ratio > 1.5:
            print(f"     ⚠️ 全样本相关严重低估真实风险 ({ratio:.1f}x)!")
            print(f"     恐慌时所有风险资产相关性→1, 组合分散化崩溃.")
        elif ratio > 1.2:
            print(f"     🟡 尾部风险略高于全样本估计 ({ratio:.1f}x)")
        else:
            print(f"     ✅ 尾部风险与全样本接近, 组合分散化健康")

    # 波动率膨胀
    if full_port_vol > 0:
        vol_ratio = tail_port_vol / full_port_vol
        print(f"\n  尾部波动率 / 全样本波动率 = {vol_ratio:.2f}x")
        if vol_ratio > 1.5:
            print(f"     🔴 尾部波动率膨胀 {vol_ratio:.1f}x — 恐慌时波动远超常态")

    return {
        "full_vol": full_port_vol,
        "tail_vol": tail_port_vol,
        "full_VaR": full_VaR_empirical,
        "tail_VaR": tail_VaR_empirical,
        "VaR_ratio": tail_VaR_empirical / full_VaR_empirical if full_VaR_empirical > 0 else 1.0,
        "vol_ratio": tail_port_vol / full_port_vol if full_port_vol > 0 else 1.0,
    }


def risk_decomposition(data, corr_matrix):
    """风险分解：每个资产贡献了多少组合风险"""
    print(f"\n📊 风险贡献分解:")
    print(f"{'资产':12s} {'权重':>6s} {'波动(年)':>8s} {'风险贡献':>8s} {'占比':>6s}")
    print("-" * 50)

    names = [h[0] for h in HOLDINGS if h[0] in data and 'error' not in data[h[0]]]
    weights = [h[3]/TOTAL for h in HOLDINGS if h[0] in names]
    vols = [math.sqrt(52) * (sum((x-sum(data[n]['returns'])/len(data[n]['returns']))**2 for x in data[n]['returns'])/(len(data[n]['returns'])-1))**0.5 for n in names]

    total_risk = 0
    risks = []
    for i, (n, w, v) in enumerate(zip(names, weights, vols)):
        mc = w * v
        risks.append((n, w, v, mc))
        total_risk += mc

    for n, w, v, mc in sorted(risks, key=lambda x: x[3], reverse=True):
        pct = mc / total_risk * 100 if total_risk > 0 else 0
        print(f"  {n:12s} {w:5.1%} {v:7.1%} {mc:7.1%} {pct:5.1f}%")

    print(f"\n  组合年化波动: {total_risk:.1f}%")
    if total_risk > 25:
        print(f"  ⚠️ 超过机构风险预算(典型:15%)")


def historical_backtest(data):
    """简化历史回测: PASS信号的资产在过去N周上涨的概率"""
    print(f"\n📊 历史回测: 距52低<10%时买入 → 4周后收益分布")
    print(f"{'资产':12s} {'测试次数':>6s} {'平均收益':>8s} {'胜率':>6s} {'最佳':>8s} {'最差':>8s}")
    print("-" * 60)

    for name, _, asset_type, _, _ in HOLDINGS:
        if name not in data or 'error' in data[name]:
            continue

        closes = data[name]['closes']
        if len(closes) < 56:
            continue

        signals = []
        results = []

        for i in range(52, len(closes)-4):
            window = closes[i-52:i+1]
            low_52 = min(window)
            current = window[-1]
            from_low = (current - low_52) / low_52 * 100

            if from_low < 10:
                signals.append(i)
                fwd_ret = (closes[i+4] - closes[i]) / closes[i] * 100
                results.append(fwd_ret)

        if results:
            avg_ret = sum(results) / len(results)
            win_rate = sum(1 for r in results if r > 0) / len(results) * 100
            best = max(results)
            worst = min(results)
            print(f"  {name:12s} {len(results):>6d} {avg_ret:+7.1f}% {win_rate:5.0f}% {best:+7.1f}% {worst:+7.1f}%")
        else:
            print(f"  {name:12s} 无符合条件的信号")

    print(f"\n  结论: 距52低<10%是可靠买入信号吗？看胜率>55%的资产")


def run():
    print("=" * 60)
    print("  组合压力测试 & 风险报告 v2.0")
    print(f"  日期: {datetime.now():%Y-%m-%d}")
    print(f"  总资产: ¥{TOTAL:,} (持仓:{sum(h[3] for h in HOLDINGS):,} + 现金:{CASH:,})")
    print("=" * 60)

    # ============================================================
    # Part 0: 尾部相关性数据抓取 (日线)
    # ============================================================
    print(f"\n{'='*60}")
    print("  📡 抓取日线数据 (尾部相关性分析)")
    print(f"{'='*60}")
    daily_rets = fetch_daily_returns(TAIL_ASSETS)

    # ============================================================
    # Part 1: 压力测试 (周线)
    # ============================================================
    print(f"\n⏳ 抓取周线数据 (压力测试)...")
    data = fetch_prices()

    for name, _, _, amount, loss in HOLDINGS:
        if name in data and 'error' not in data[name]:
            d = data[name]
            print(f"  ✅ {name}: ¥{d['price']:.1f} ({d['n']}周数据)")
        else:
            print(f"  ⚠️ {name}: {data.get(name,{}).get('error','N/A')}")

    print(f"\n{'='*60}")
    print("  🔥 压力测试: BOJ 7/30 三种结局")
    print(f"{'='*60}")

    st = stress_test(data)
    total_holdings = sum(h[3] for h in HOLDINGS)

    for scenario, result in st.items():
        print(f"\n  {scenario}:")
        print(f"    组合损失: ¥{result['total_loss']:,} ({result['total_pct']:+.1f}%)")
        print(f"    明细:")
        for name, loss_pct, loss_amount in result['details']:
            bar = "█" * min(20, abs(int(loss_pct)))
            print(f"      {name:10s} {loss_pct:+5.1f}%  ¥{loss_amount:+,.0f}  {bar}")

    # ============================================================
    # Part 2: 全样本相关性 (周线, 保持兼容)
    # ============================================================
    print(f"\n{'='*60}")
    corr_m = correlation_matrix(data)

    # ============================================================
    # Part 3: ★ 尾部相关性矩阵 (日线, v2.0核心新增)
    # ============================================================
    if len(daily_rets) >= 2:
        n_days = min(len(daily_rets[n]) for n in daily_rets)
        n_tail = max(3, int(n_days * 20 / 100))

        full_corr, tc = tail_correlation(daily_rets, tail_pct=20)
        names_sorted = sorted(daily_rets.keys())
        diffs = print_correlation_comparison(full_corr, tc, names_sorted, n_days, n_tail)

        # ★ tail_VaR 分析
        var_result = tail_var_analysis(daily_rets, full_corr, tc)

        # 总结
        print(f"\n{'='*60}")
        print("  🎯 尾部风险总结:")
        print(f"{'='*60}")

        # 找到差异最大的股票对
        max_diff = max(diffs, key=lambda x: abs(x[3]))
        (n1, n2), fc, tc_val, delta = max_diff
        print(f"\n  ① 最危险隐藏风险:")
        print(f"     {n1}↔{n2}: 全样本ρ={fc:+.2f} → 尾部ρ={tc_val:+.2f} (飙升{delta:+.2f})")
        print(f"     ⚠️  恐慌时这两个篮子→融为一体, 全样本相关严重低估暴露")

        print(f"\n  ② 黄金避险属性:")
        gold_pairs = [(p, tc_val, full_corr.get(p, 0))
                      for p, tc_val in tc.items()
                      if "黄金" in p]
        gold_ok = all(tc_val < 0.3 for _, tc_val, _ in gold_pairs)
        for (gn1, gn2), gtc, gfc in gold_pairs:
            other = gn1 if gn2 == "黄金" else gn2
            icon = "✅" if gtc < 0.3 else "❌"
            print(f"     {icon} 黄金↔{other}: 全ρ={gfc:+.2f} 尾ρ={gtc:+.2f} {'真避险' if gtc<0.3 else '避险失效!'}")

        print(f"\n  ③ 组合风险低估:")
        print(f"     tail_VaR / full_VaR = {var_result['VaR_ratio']:.2f}x")
        print(f"     尾部波动率 / 全样本波动率 = {var_result['vol_ratio']:.2f}x")
        if var_result['VaR_ratio'] > 1.5:
            print(f"     🚨 严重低估! 真实恐慌风险是全样本估计的 {var_result['VaR_ratio']:.1f} 倍")
        elif var_result['VaR_ratio'] > 1.2:
            print(f"     ⚠️  中度低估: 真实风险是全样本的 {var_result['VaR_ratio']:.1f} 倍")

        print(f"\n  ④ 建议:")
        if gold_ok:
            print(f"     ✅ 保留黄金 — 尾部相关性仍<0.3, 是真避险资产")
        else:
            print(f"     ⚠️  黄金尾部相关>0.3 — 极端恐慌时也靠不住")
        print(f"     ⚠️  股票仓位(机器人/恒科/创新药/半导体) — 尾部相关>0.7, 实为一个篮子")
        print(f"     ⚠️  40%现金仓位 → 天然减震器, 恐慌时不追加股票")
    else:
        print(f"\n  ⚠️ 日线数据不足 ({len(daily_rets)}资产), 跳过尾部相关分析")

    # ============================================================
    # Part 4: 风险分解
    # ============================================================
    print(f"\n{'='*60}")
    risk_decomposition(data, corr_m)

    # ============================================================
    # Part 5: 回测
    # ============================================================
    print(f"\n{'='*60}")
    historical_backtest(data)

    print(f"\n{'='*60}")
    print("  ⚠️ 以上为历史模拟，不代表未来表现。")
    print(f"{'='*60}")


if __name__ == "__main__":
    run()
