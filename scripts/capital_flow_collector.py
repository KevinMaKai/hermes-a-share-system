#!/usr/bin/env python3
"""
行业主力资金采集器
==================
每个交易日由 pipeline_collect.py 调用
采集 EastMoney 概念板块主力资金流向 → 缓存到 ~/.hermes/macro_data/

缓存有效期为当日（每天刷新）
"""

import os, json, urllib.request
from datetime import datetime

OUTPUT_DIR = os.path.expanduser("~/.hermes/macro_data")
os.makedirs(OUTPUT_DIR, exist_ok=True)
today = datetime.now().strftime("%Y%m%d")

# ============================================================
# 概念板块代码表（BK代码 → ETF映射）
# ============================================================
SECTOR_MAP = {
    "机器人":     "BK0890",
    "创新药":     "BK1041",
    "半导体":     "BK1036",
    "人工智能":    "BK0800",
    "芯片":       "BK0900",
    "算力":       "BK1134",
    "云计算":     "BK0579",
    "5G":         "BK0508",
    "恒生科技":    "BK1079",
    "科创50":     "BK0999",
    "稀有金属":    "BK0465",
    "机床":       "BK1135",
    "大数据":     "BK0637",
    "医药":       "BK0463",
    "白酒":       "BK0477",
    "消费":       "BK0466",
    "养殖":       "BK0474",
    "中证500":    "BK0700",
    "沪深300":    "BK0500",
    "创业板":     "BK0457",
}

def fetch_all_sectors():
    """批量抓取所有概念板块主力资金"""
    results = {"date": today, "sectors": {}, "market_summary": {}}
    
    for name, bkcode in SECTOR_MAP.items():
        try:
            url = (f"https://push2.eastmoney.com/api/qt/stock/fflow/daykline/get"
                   f"?lmt=1&klt=1&fields1=f1,f2,f3,f7"
                   f"&fields2=f51,f52,f53,f54,f55,f56,f57"
                   f"&secid=90.{bkcode}")
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0",
                "Referer": "https://data.eastmoney.com/"
            })
            with urllib.request.urlopen(req, timeout=6) as r:
                d = json.loads(r.read())
            kl = d.get("data", {}).get("klines", [])
            
            if kl:
                p = kl[-1].split(',')
                results["sectors"][name] = {
                    "date": p[0],
                    "主力": round(float(p[1])/1e8, 1) if len(p)>1 else 0,
                    "小单": round(float(p[2])/1e8, 1) if len(p)>2 else 0,
                    "中单": round(float(p[3])/1e8, 1) if len(p)>3 else 0,
                    "大单": round(float(p[4])/1e8, 1) if len(p)>4 else 0,
                    "超大单": round(float(p[5])/1e8, 1) if len(p)>5 else 0,
                }
        except Exception as e:
            results["sectors"][name] = {"error": str(e)[:60]}
    
    # 全市场主力（上证指数）
    try:
        url = ("https://push2.eastmoney.com/api/qt/stock/fflow/daykline/get"
               "?lmt=1&klt=1&fields1=f1,f2,f3,f7"
               "&fields2=f51,f52,f53,f54,f55,f56,f57"
               "&secid=1.000001")
        req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as r:
            d = json.loads(r.read())
        kl = d.get("data", {}).get("klines", [])
        if kl:
            p = kl[-1].split(',')
            results["market_summary"] = {
                "date": p[0],
                "主力": round(float(p[1])/1e8, 1) if len(p)>1 else 0,
                "小单": round(float(p[2])/1e8, 1) if len(p)>2 else 0,
                "中单": round(float(p[3])/1e8, 1) if len(p)>3 else 0,
                "大单": round(float(p[4])/1e8, 1) if len(p)>4 else 0,
                "超大单": round(float(p[5])/1e8, 1) if len(p)>5 else 0,
            }
    except: pass
    
    # 保存缓存文件
    outfile = os.path.join(OUTPUT_DIR, f"sector_flow_{today}.json")
    with open(outfile, 'w') as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    
    # 打印摘要
    ok = sum(1 for v in results["sectors"].values() if "error" not in v)
    print(f"✅ 行业资金采集完成: {ok}/{len(SECTOR_MAP)}个板块")
    
    # Top5 流出/流入
    ranked = [(k, v["主力"]) for k, v in results["sectors"].items() if "主力" in v]
    ranked.sort(key=lambda x: x[1])
    print("\n📊 主力资金排名:")
    for name, flow in ranked[:5]:
        print(f"  🔴 {name:8s} 主力{flow:+.0f}亿")
    for name, flow in ranked[-3:]:
        if flow > 0:
            print(f"  🟢 {name:8s} 主力{flow:+.0f}亿")
    
    if results["market_summary"]:
        ms = results["market_summary"]
        print(f"\n📈 全市场: 主力{ms['主力']:+.0f}亿 | 超大{ms['超大单']:+.0f}亿 | 大单{ms['大单']:+.0f}亿")

if __name__ == "__main__":
    fetch_all_sectors()
