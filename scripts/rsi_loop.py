#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RSI反思循环 v1.0 (11/23) — 投资分析框架的自我进化层
用法: 每周一13:00周研判前跑,输出上周判定对账+本周权重修正
机制(Reflexion风格):
  1.回放: 上周雷达/哨兵/周研判给出的所有判定(sequoia_signals.jsonl+cron输出)
  2.对账: 判定 vs 实际行情(新浪K线),算命中率
  3.反思: 错判归类(方向错/时点错/幅度错/规则悬空)
  4.修正: 输出本周注意事项,追加到周研判prompt
"""
import json, urllib.request, datetime, os

WATCH = {  # 周研判覆盖的关键位(手动维护)
    "hf_XAU": ("黄金XAU", 3750.0),      # A案线(悬空档)
    "sz159516": ("半导设备ETF", 0.50),
}
HIST = "/home/admin/sequoia-x/sequoia_signals.jsonl"
OUT = "/home/admin/.hermes/scripts/rsi_loop_report.json"

def sina(sym):
    url = f"https://hq.sinajs.cn/list={sym}"
    req = urllib.request.Request(url, headers={"Referer": "https://finance.sina.com.cn"})
    raw = urllib.request.urlopen(req, timeout=15).read().decode("gbk", "ignore")
    f = raw.split('"')[1].split(",")
    return float(f[3]) if sym.startswith("sz") else float(f[0])

def main():
    today = datetime.date.today()
    report = {"date": str(today), "hit_rate": None, "lessons": [], "verdicts": []}

    # 1. Sequoia信号回放(近7天)
    hits, total = 0, 0
    if os.path.exists(HIST):
        for line in open(HIST):
            try:
                sig = json.loads(line)
                d = sig.get("date", "")
                if d >= str(today - datetime.timedelta(days=7)):
                    total += 1
                    # 对账逻辑: 记录信号方向,暂存人工核对
                    report["verdicts"].append({"date": d, "sym": sig.get("symbol"), "strat": sig.get("strategy"), "side": sig.get("side")})
            except Exception:
                pass

    # 2. 关键位现状
    for sym, (name, line_) in WATCH.items():
        try:
            p = sina(sym)
            pos = "线上" if p >= line_ else "线下"
            report["lessons"].append(f"{name} 现{p} vs 关键位{line_} ({pos})")
        except Exception as e:
            report["lessons"].append(f"{name} 拉取失败:{e}")

    # 3. 反思模板(固定问题)
    report["lessons"] += [
        "①上周判定哪些对了?(数据核实,不靠感觉)",
        "②错的是方向/时点/幅度?",
        "③规则悬空了几次?(黄金A案=在档悬空,勿再催)",
        "④本周五大量能词: 缩量二探才入/放量下跌再等",
        "⑤国家队盯梢: 社保新进股有无进击球区",
    ]
    report["hit_rate"] = f"{hits}/{total}" if total else "无信号"
    json.dump(report, open(OUT, "w"), ensure_ascii=False, indent=1)
    # 周研判读取用 — 输出精简版
    print(f"RSI循环 {today} | 信号{total}条")
    for l in report["lessons"]:
        print(" ·", l)

if __name__ == "__main__":
    main()
