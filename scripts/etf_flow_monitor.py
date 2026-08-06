#!/usr/bin/env python3
"""
ETF资金流监测模块 v1.0
======================
追踪ETF层面的资金进出信号，包括：
  1. 成交量异常（量比突增 = 资金异动）
  2. 连续放量/缩量趋势
  3. 多只同类ETF共振（板块级资金流向）

数据源：新浪财经K线API（免费、稳定）
使用：
  python3 etf_flow_monitor.py              # 监测全部ETF
  python3 etf_flow_monitor.py 黄金          # 只看黄金ETF
  python3 etf_flow_monitor.py 半导体        # 只看相关ETF
"""

import urllib.request, json, sys
from datetime import datetime

# ===== 监测池 =====
ETF_POOL = {
    # 黄金
    "sh518880": {"name": "黄金ETF华安", "category": "黄金"},
    "sh518800": {"name": "黄金ETF国泰", "category": "黄金"},
    "sz159934": {"name": "黄金ETF易方达", "category": "黄金"},
    # 持仓ETF
    "sz159516": {"name": "半导体设备ETF", "category": "半导体"},
    "sz159770": {"name": "机器人ETF", "category": "机器人"},
    "sz159992": {"name": "创新药ETF", "category": "创新药"},
    # 观察列表
    "sz159840": {"name": "锂电池ETF", "category": "锂电池"},
    "sh561560": {"name": "电力ETF", "category": "电力"},
}

def fetch_kline(symbol, datalen=30):
    """从新浪财经获取日K线"""
    url = f"http://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData?symbol={symbol}&scale=240&ma=no&datalen={datalen}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8", errors="ignore"))
    except:
        return []

def analyze_flow(symbol, name, category):
    """分析单只ETF的资金流特征"""
    data = fetch_kline(symbol)
    if not data or len(data) < 10:
        return None

    closes = [float(d["close"]) for d in data]
    vols = [float(d["volume"]) for d in data]
    amounts = [vols[i] * closes[i] for i in range(len(closes))]

    # 近5日 vs 前20日均量
    recent5_avg = sum(amounts[-5:]) / 5
    prev20 = amounts[-25:-5] if len(amounts) >= 25 else amounts[:-5]
    prev20_avg = sum(prev20) / len(prev20) if prev20 else recent5_avg
    vol_ratio = recent5_avg / prev20_avg if prev20_avg > 0 else 1

    # 连续放量天数（当日成交额 > 20日均额）
    consec_heavy = 0
    for a in reversed(amounts):
        ma20 = sum(amounts[-20:]) / min(20, len(amounts))
        if a > ma20 * 1.3:
            consec_heavy += 1
        else:
            break

    # 连续缩量天数
    consec_light = 0
    for a in reversed(amounts):
        ma20 = sum(amounts[-20:]) / min(20, len(amounts))
        if a < ma20 * 0.7:
            consec_light += 1
        else:
            break

    # 最近5天逐日
    daily = []
    for i in range(-5, 0):
        if abs(i) <= len(data):
            idx = len(data) + i
            d = data[idx]
            close = float(d["close"])
            prev_close = float(data[idx-1]["close"]) if idx > 0 else close
            chg = (close/prev_close - 1) * 100 if prev_close > 0 else 0
            amt = float(d["volume"]) * close / 1e8
            daily.append({"date": d["day"], "close": close, "chg": chg, "amount": amt})

    # 最近5日累计涨跌
    chg5 = (closes[-1] / closes[-6] - 1) * 100 if len(closes) >= 6 else 0

    # 最新量比（今日 vs 5日均量）
    latest_amt = amounts[-1]
    ma5_amt = sum(amounts[-6:-1]) / 5 if len(amounts) >= 6 else latest_amt
    latest_qr = latest_amt / ma5_amt if ma5_amt > 0 else 1

    # 单日异动：今天成交额 vs 5日均量
    latest_vs_ma5 = latest_amt / ma5_amt if ma5_amt > 0 else 1

    # 判断（灵敏度: 量比1.5x即触发）
    if vol_ratio > 1.5 and chg5 > 0:
        signal = "🔴放量流入"
    elif vol_ratio > 1.5 and chg5 < -1:
        signal = "🟢放量流出"
    elif latest_vs_ma5 > 2.5 and chg5 > 0:
        signal = f"🟡单日放量+{latest_vs_ma5:.0f}x"
    elif vol_ratio < 0.7:
        signal = "⚪缩量观望"
    elif consec_heavy >= 3:
        signal = f"🟡连续{consec_heavy}日放量"
    else:
        signal = "⚪正常"

    return {
        "symbol": symbol,
        "name": name,
        "category": category,
        "close": closes[-1],
        "chg5": chg5,
        "vol_ratio": vol_ratio,
        "latest_qr": latest_qr,
        "latest_amount": latest_amt / 1e8,
        "consec_heavy": consec_heavy,
        "consec_light": consec_light,
        "signal": signal,
        "daily": daily,
    }

def run(category_filter=None):
    """运行监测"""
    print("=" * 60)
    print("  💹 ETF资金流监测")
    print(f"  {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print("=" * 60)

    results = []
    for symbol, info in ETF_POOL.items():
        if category_filter and category_filter not in info["category"]:
            continue
        r = analyze_flow(symbol, info["name"], info["category"])
        if r:
            results.append(r)

    # 按量比排序（异动优先）
    results.sort(key=lambda x: x["vol_ratio"], reverse=True)

    # 汇总
    print(f"\n{'ETF':>16} {'最新价':>8} {'5日涨跌':>7} {'5日量比':>6} {'今日量比':>6} {'信号':>12}")
    print("-" * 66)
    for r in results:
        print(f'{r["name"]:>16} {r["close"]:>8.3f} {r["chg5"]:>+6.1f}% {r["vol_ratio"]:>5.1f}x {r["latest_qr"]:>5.1f}x {r["signal"]}')

    # 异动详情（5日量比>1.5 或 今日量比>2 或 连续放量）
    anomalies = [r for r in results if r["vol_ratio"] > 1.5 or r["latest_qr"] > 2 or r["consec_heavy"] >= 3]
    if anomalies:
        print(f"\n{'='*60}")
        print("  ⚠️ 资金异动详情")
        print(f"{'='*60}")
        for r in anomalies:
            print(f"\n  {r['name']} ({r['symbol']})")
            print(f"  近5日均量/前20日均量 = {r['vol_ratio']:.1f}x")
            if r["consec_heavy"] >= 3:
                print(f"  ⚡ 连续{r['consec_heavy']}日放量!")
            for d in r["daily"]:
                marker = "★" if d["chg"] > 1 else ("▼" if d["chg"] < -1 else " ")
                print(f"    {marker} {d['date']} 收盘{d['close']:.3f} {d['chg']:+.1f}% 成交{d['amount']:.1f}亿")
    else:
        print("\n  ✅ 无明显资金异动")

    # 板块共振检测
    if len(results) >= 2:
        categories = {}
        for r in results:
            cat = r["category"]
            if cat not in categories:
                categories[cat] = []
            categories[cat].append(r)
        for cat, items in categories.items():
            if len(items) >= 2:
                avg_ratio = sum(i["vol_ratio"] for i in items) / len(items)
                all_up = all(i["chg5"] > 0 for i in items)
                if avg_ratio > 1.3:
                    direction = "同向流入" if all_up else "同向流出"
                    print(f"\n  🔥 {cat}板块共振: {len(items)}只ETF平均量比{avg_ratio:.1f}x, {direction}")

    return results

if __name__ == "__main__":
    cat = sys.argv[1] if len(sys.argv) > 1 else None
    run(cat)
