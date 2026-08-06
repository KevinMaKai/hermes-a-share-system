#!/usr/bin/env python3
"""
期货资金流监测模块 v1.0
======================
追踪国内主要期货品种的资金进出，核心指标：
  1. 持仓量变化（持仓量增减=资金流入/流出的硬指标）
  2. 成交量异动（量比突增=短线资金涌入）
  3. 多品种共振（同类品种同向 = 趋势确认）

数据源：akshare (新浪期货日线)
使用：
  python3 futures_flow_monitor.py              # 全部品种
  python3 futures_flow_monitor.py 贵金属        # 只看贵金属
"""

import sys, math
from datetime import datetime

try:
    import akshare as ak
    import pandas as pd
except ImportError:
    print("ERROR: 需要 akshare 和 pandas。运行 pip3 install akshare pandas")
    sys.exit(1)

# ===== 监测品种 =====
FUTURES_POOL = {
    # 贵金属
    "AU0":  {"name": "黄金",   "category": "贵金属", "exchange": "SHFE"},
    "AG0":  {"name": "白银",   "category": "贵金属", "exchange": "SHFE"},
    # 有色金属
    "CU0":  {"name": "沪铜",   "category": "有色",   "exchange": "SHFE"},
    "AL0":  {"name": "沪铝",   "category": "有色",   "exchange": "SHFE"},
    "NI0":  {"name": "沪镍",   "category": "有色",   "exchange": "SHFE"},
    # 黑色
    "RB0":  {"name": "螺纹钢", "category": "黑色",   "exchange": "SHFE"},
    "I0":   {"name": "铁矿石", "category": "黑色",   "exchange": "DCE"},
    "J0":   {"name": "焦炭",   "category": "黑色",   "exchange": "DCE"},
    # 能源化工
    "SC0":  {"name": "原油",   "category": "能化",   "exchange": "INE"},
    "FU0":  {"name": "燃料油", "category": "能化",   "exchange": "SHFE"},
    "TA0":  {"name": "PTA",   "category": "能化",   "exchange": "CZCE"},
    "MA0":  {"name": "甲醇",   "category": "能化",   "exchange": "CZCE"},
    # 农产品
    "M0":   {"name": "豆粕",   "category": "农产品", "exchange": "DCE"},
    "Y0":   {"name": "豆油",   "category": "农产品", "exchange": "DCE"},
    "P0":   {"name": "棕榈油", "category": "农产品", "exchange": "DCE"},
    "C0":   {"name": "玉米",   "category": "农产品", "exchange": "DCE"},
    "SR0":  {"name": "白糖",   "category": "农产品", "exchange": "CZCE"},
    "CF0":  {"name": "棉花",   "category": "农产品", "exchange": "CZCE"},
    # 养殖
    "LH0":  {"name": "生猪",   "category": "养殖",   "exchange": "DCE"},
    "JD0":  {"name": "鸡蛋",   "category": "养殖",   "exchange": "DCE"},
    # 金融期货
    "IF0":  {"name": "沪深300", "category": "股指",  "exchange": "CFFEX"},
    "IC0":  {"name": "中证500", "category": "股指",  "exchange": "CFFEX"},
    "IH0":  {"name": "上证50",  "category": "股指",  "exchange": "CFFEX"},
    "IM0":  {"name": "中证1000","category": "股指",  "exchange": "CFFEX"},
    # 国债
    "T0":   {"name": "十债",   "category": "国债",   "exchange": "CFFEX"},
    "TF0":  {"name": "五债",   "category": "国债",   "exchange": "CFFEX"},
}

def fetch_daily(symbol, days=30):
    """获取期货日线数据（含持仓量）"""
    try:
        df = ak.futures_zh_daily_sina(symbol=symbol)
        if df is None or len(df) == 0:
            return None
        df = df.tail(days).copy()
        df["date"] = pd.to_datetime(df["date"])
        return df
    except Exception as e:
        return None

def analyze_flow(symbol, name, category):
    """分析单品种资金流"""
    df = fetch_daily(symbol)
    if df is None or len(df) < 10:
        return None

    latest = df.iloc[-1]
    closes = df["close"].tolist()
    vols = df["volume"].tolist()
    holds = df["hold"].tolist()

    # 持仓量变化（核心！）
    hold_now = holds[-1]
    hold_5d_ago = holds[-6] if len(holds) >= 6 else holds[0]
    hold_20d_ago = holds[-21] if len(holds) >= 21 else holds[0]
    
    hold_chg_5d = hold_now - hold_5d_ago
    hold_chg_pct_5d = (hold_chg_5d / hold_5d_ago * 100) if hold_5d_ago > 0 else 0
    hold_chg_20d = hold_now - hold_20d_ago
    hold_chg_pct_20d = (hold_chg_20d / hold_20d_ago * 100) if hold_20d_ago > 0 else 0

    # 价格涨跌
    price = closes[-1]
    prev_close = closes[-2] if len(closes) >= 2 else price
    chg_today = (price / prev_close - 1) * 100 if prev_close > 0 else 0
    chg_5d = (price / closes[-6] - 1) * 100 if len(closes) >= 6 else 0

    # 成交量比
    vol_today = vols[-1]
    vol_ma5 = sum(vols[-6:-1]) / 5 if len(vols) >= 6 else vol_today
    vol_ratio = vol_today / vol_ma5 if vol_ma5 > 0 else 1

    # 判断资金流方向
    # 持仓量增+价格涨 = 多头增仓（资金流入做多）
    # 持仓量增+价格跌 = 空头增仓（资金流入做空）
    # 持仓量减 = 资金流出（多空平仓）
    if hold_chg_pct_5d > 5 and chg_5d > 0:
        flow = "🔴多头增仓"
    elif hold_chg_pct_5d > 5 and chg_5d < -1:
        flow = "🟢空头增仓"
    elif hold_chg_pct_5d < -5:
        flow = "⚪资金流出"
    elif hold_chg_pct_5d > 2 and chg_5d > 0:
        flow = "🟡多头小幅增"
    elif hold_chg_pct_5d > 2 and chg_5d < 0:
        flow = "🟡空头小幅增"
    else:
        flow = "⚪稳定"

    # 持仓量趋势（连续增/减天数）
    consec_inc = 0
    for i in range(len(holds)-1, 0, -1):
        if holds[i] > holds[i-1]:
            consec_inc += 1
        else:
            break
    consec_dec = 0
    for i in range(len(holds)-1, 0, -1):
        if holds[i] < holds[i-1]:
            consec_dec += 1
        else:
            break

    return {
        "symbol": symbol,
        "name": name,
        "category": category,
        "price": price,
        "chg_today": chg_today,
        "chg_5d": chg_5d,
        "hold": hold_now,
        "hold_chg_5d": hold_chg_5d,
        "hold_chg_pct_5d": hold_chg_pct_5d,
        "hold_chg_pct_20d": hold_chg_pct_20d,
        "vol_ratio": vol_ratio,
        "flow": flow,
        "consec_inc": consec_inc,
        "consec_dec": consec_dec,
    }

def run(category_filter=None):
    print("=" * 72)
    print("  🔥 期货资金流监测")
    print(f"  {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print("=" * 72)

    results = []
    for symbol, info in FUTURES_POOL.items():
        if category_filter and category_filter not in info["category"]:
            continue
        r = analyze_flow(symbol, info["name"], info["category"])
        if r:
            results.append(r)

    # 按持仓量变化幅度排序
    results.sort(key=lambda x: abs(x["hold_chg_pct_5d"]), reverse=True)

    # 汇总表
    print(f"\n{'品种':>8} {'现价':>8} {'5日涨':>7} {'持仓量':>10} {'5日持仓增减':>12} {'量比':>6} {'资金方向':>10}")
    print("-" * 72)
    for r in results:
        hold_str = f"{r['hold']:,.0f}"
        chg_str = f"{r['hold_chg_5d']:+,.0f}({r['hold_chg_pct_5d']:+.1f}%)"
        print(f"{r['name']:>8} {r['price']:>8.1f} {r['chg_5d']:>+6.1f}% {hold_str:>10} {chg_str:>16} {r['vol_ratio']:>5.1f}x {r['flow']}")

    # 资金流入/流出排行
    inflows = sorted([r for r in results if r["hold_chg_pct_5d"] > 3], 
                     key=lambda x: x["hold_chg_pct_5d"], reverse=True)
    outflows = sorted([r for r in results if r["hold_chg_pct_5d"] < -3],
                      key=lambda x: x["hold_chg_pct_5d"])

    if inflows:
        print(f"\n{'='*72}")
        print("  📈 资金流入TOP（持仓量5日增幅最大）")
        print(f"{'='*72}")
        for r in inflows[:8]:
            trend = f"连续{r['consec_inc']}日增仓" if r["consec_inc"] >= 3 else ""
            print(f"  {r['name']:>8} 持仓{r['hold']:,.0f}手 增{r['hold_chg_pct_5d']:+.1f}% 价格{r['chg_5d']:+.1f}% {r['flow']} {trend}")

    if outflows:
        print(f"\n{'='*72}")
        print("  📉 资金流出TOP（持仓量5日减幅最大）")
        print(f"{'='*72}")
        for r in outflows[:8]:
            trend = f"连续{r['consec_dec']}日减仓" if r["consec_dec"] >= 3 else ""
            print(f"  {r['name']:>8} 持仓{r['hold']:,.0f}手 减{r['hold_chg_pct_5d']:+.1f}% 价格{r['chg_5d']:+.1f}% {r['flow']} {trend}")

    # 板块共振
    categories = {}
    for r in results:
        cat = r["category"]
        if cat not in categories:
            categories[cat] = []
        categories[cat].append(r)
    
    for cat, items in categories.items():
        if len(items) >= 2:
            avg_hold_chg = sum(i["hold_chg_pct_5d"] for i in items) / len(items)
            if abs(avg_hold_chg) > 5:
                direction = "资金流入" if avg_hold_chg > 0 else "资金流出"
                names = " ".join(f"{i['name']}" for i in items)
                print(f"\n  🔥 {cat}板块共振: {names} 平均持仓变化{avg_hold_chg:+.1f}% → {direction}")

    return results

if __name__ == "__main__":
    cat = sys.argv[1] if len(sys.argv) > 1 else None
    run(cat)
