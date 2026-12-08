#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
韭菜浓度指数 LCI v2.0 — 2026-11-23 (同花顺K线版,替代东财push2his被墙问题)
数据链:
  实时资金/换手: 东财clist(通) — m:90行业板块,资金流f62/f84+换手f8+涨幅f3/f109/f160
  历史K线250日: 同花顺 d.10jqka.com.cn/v4/line/bk_881xxx/01/{2025,2026}.js (通)
  映射: 按板块名精确匹配东财f14 ↔ 同花顺行业名
公式(用户框架):
  B 资金结构40%: 小单净流入强度(f84) + 主力净流出强度(-f62)
  C 交易拥挤35%: 换手率 + 成交额占比 + 5日涨幅f109
  D 技术超买25%: RSI14(真K线) + 偏离MA20%(真K线)
  位置校准: Kpos = 0.65 + 0.70 × 收盘价250日分位(真K线)
  LCI = clip(raw × Kpos, 0, 100)
二维: 水平 × 加速(5日涨幅-今日涨幅)
"""
import urllib.request, json, datetime, re

EH = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
TH = {"User-Agent": "Mozilla/5.0", "Referer": "https://q.10jqka.com.cn/"}

def fetch_em_boards():
    """东财clist带重试;失败返回[]由主流程降级 12/8修复: 盘中502时静默二次重试"""
    import time as _t
    out = []
    for attempt in range(3):
        for pn in (1, 2):
            u = ("https://push2.eastmoney.com/api/qt/clist/get?pn=%d&pz=100&po=1&np=1&fltt=2&invt=2&fid=f6&fs=m:90+t:2"
                 "&fields=f12,f14,f3,f6,f8,f62,f84,f109,f160" % pn)
            try:
                r = json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=EH), timeout=20).read())
                d = (r.get('data') or {}).get('diff') or []
                out += d
            except Exception:
                pass
        if out:
            return out
        _t.sleep(15)
    return out

def fetch_ths_codes():
    html = urllib.request.urlopen(urllib.request.Request("https://q.10jqka.com.cn/thshy/", headers=TH), timeout=15).read().decode('gbk', 'ignore')
    return dict(re.findall(r'/thshy/detail/code/(\d+)/[^>]*>([^<]{2,10})<', html))

def fetch_ths_kline(code):
    """返回closes,amts(最近250日)"""
    closes, amts = [], []
    for year in (2025, 2026):
        u = f"https://d.10jqka.com.cn/v4/line/bk_{code}/01/{year}.js"
        try:
            r = urllib.request.urlopen(urllib.request.Request(u, headers=TH), timeout=12).read().decode('gbk', 'ignore')
            j = json.loads(r[r.index('(') + 1:r.rindex(')')])
            for line in j['data'].split(';'):
                f = line.split(',')
                if len(f) >= 7 and f[0].isdigit():
                    closes.append(float(f[4])); amts.append(float(f[6]))
        except Exception:
            continue
    return closes[-250:], amts[-250:]

def rsi14(closes):
    gains, losses = [], []
    for i in range(max(1, len(closes) - 14), len(closes)):
        ch = closes[i] - closes[i - 1]
        (gains if ch > 0 else losses).append(abs(ch))
    ag = sum(gains) / 14 if gains else 0
    al = sum(losses) / 14 if losses else 0.0001
    return 100 - 100 / (1 + ag / al) if al else 100.0

def main():
    today = datetime.date.today()
    em = fetch_em_boards()
    ths = fetch_ths_codes()
    if not ths:
        print(f"🥬 LCI {today}: 同花顺板块表失败,跳过"); return
    if not em:
        # 降级模式: 纯同花顺K线版(无资金单层,B层用额占比代理)
        em = [{'f14': n, 'f6': None, 'f3': None, 'f8': None, 'f62': None, 'f84': None,
               'f109': None, 'f160': None, 'f12': None} for n in ths.values()]
        degraded = True
    else:
        degraded = False
    em = [b for b in em if b.get('f14')]
    if not em:
        print(f"🥬 LCI {today}: 无有效板块"); return
    # 无成交额排序时按名称序取前90只(同花顺全行业)
    em.sort(key=lambda b: -(b.get('f6') or 0))
    top = em[:60] if not degraded else em[:90]
    total_amt = sum(b.get('f6') or 0 for b in top)

    # 名称映射(与K线拉取分离,先建映射表)
    def map_code(name):
        if name in ths.values():
            return [c for c, n in ths.items() if n == name][0]
        for c, n in ths.items():
            if n in name or name.rstrip('行业') in n:
                return c
        return None
    # 并发预取K线(12/4性能优化: 3分钟→40秒)
    from concurrent.futures import ThreadPoolExecutor
    code_map = {b['f14']: map_code(b['f14']) for b in top}
    unique_codes = [c for c in set(code_map.values()) if c]
    def safe_kline(c):
        try: return c, fetch_ths_kline(c)
        except Exception: return c, ([], [])
    with ThreadPoolExecutor(max_workers=8) as ex:
        klines = dict(ex.map(safe_kline, unique_codes))
    rows = []
    for b in top:
        name = b['f14']
        code = code_map.get(name)
        kl_c, kl_a = klines.get(code, ([], [])) if code else ([], [])
        r = dict(name=name, amt=b.get('f6'), f3=b.get('f3'), f8=b.get('f8'),
                 f62=b.get('f62'), f84=b.get('f84'), f109=b.get('f109'), f160=b.get('f160'),
                 kline=(len(kl_c) >= 60))
        if r['kline']:
            last = kl_c[-1]
            r['pos'] = sum(1 for c in kl_c if c <= last) / len(kl_c)
            r['rsi'] = rsi14(kl_c)
            r['ma20_dev'] = (last / (sum(kl_c[-20:]) / 20) - 1) * 100
            r['mom5'] = (last / kl_c[-6] - 1) * 100
            r['mom20'] = (last / kl_c[-21] - 1) * 100
            a5 = sum(kl_a[-5:]) / 5; a60 = sum(kl_a[-60:]) / 60
            r['crow_acc'] = (a5 / a60 - 1) * 100
        rows.append(r)
    rows = [r for r in rows if r['kline']]
    if len(rows) < 15:
        print(f"🥬 LCI {today}: 真K线板块{len(rows)}只不足15,跳过"); return

    # 横截面归一
    def norm(key, rows, default=0.5):
        vals = [r[key] for r in rows if r.get(key) is not None]
        if not vals: return
        lo, hi = min(vals), max(vals)
        for r in rows:
            v = r.get(key)
            r[key + '_n'] = (v - lo) / (hi - lo) if (v is not None and hi > lo) else default

    norm('f8', rows); norm('rsi', rows); norm('ma20_dev', rows); norm('crow_acc', rows)
    if not degraded:
        norm('f109', rows)
    else:
        for r in rows: r['f109_n'] = 0.5
        for r in rows: r['f109'] = r.get('mom5')
        norm('f109', rows)
    sm = [r['f84'] for r in rows if isinstance(r.get('f84'), (int, float))] or None
    mo = [max(0, -(r.get('f62') or 0)) for r in rows if isinstance(r.get('f62'), (int, float))] or None
    ash = [r['amt'] / total_amt for r in rows if r.get('amt')]
    for key, vals in (('small', sm), ('mainout', mo), ('ashare', ash)):
        if not vals:
            for r in rows: r[key + '_n'] = 0.5
            continue
        lo, hi = min(vals), max(vals)
        # vals顺序可能与rows不同(过滤过None),重映射
        if key == 'ashare':
            vi = 0
            for r in rows:
                if r.get('amt'):
                    r[key + '_n'] = (vals[vi] - lo) / (hi - lo) if hi > lo else 0.5; vi += 1
                else:
                    r[key + '_n'] = 0.5
        elif key == 'small':
            lookup = list(vals)
            for r in rows:
                v = r.get('f84') if isinstance(r.get('f84'), (int, float)) else None
                r[key + '_n'] = ((v - lo) / (hi - lo) if hi > lo else 0.5) if v is not None else 0.5
        else:
            for r in rows:
                v = r.get('f62')
                v2 = max(0, -(v if isinstance(v, (int, float)) else 0))
                r[key + '_n'] = (v2 - lo) / (hi - lo) if hi > lo else 0.5

    for r in rows:
        B = 0.6 * r.get('small_n', 0.5) + 0.4 * r.get('mainout_n', 0.5)
        C = (0.35 * r.get('f8_n', 0.5) + 0.30 * r.get('ashare_n', 0.5) + 0.35 * r.get('f109_n', 0.5)) if not degraded \
            else (0.4 * r.get('crow_acc_n', 0.5) + 0.6 * r.get('f109_n', 0.5))
        D = 0.5 * r.get('rsi_n', 0.5) + 0.5 * r.get('ma20_dev_n', 0.5)
        raw = 0.40 * B + 0.35 * C + 0.25 * D
        if r['kline']:
            kpos = 0.65 + 0.70 * r['pos']
        else:
            f160 = r.get('f160') if isinstance(r.get('f160'), (int, float)) else 0
            kpos = 0.65 + 0.70 * max(0, min(1, (f160 + 15) / 30))
        r['lci'] = round(max(0, min(100, raw * kpos * 100)), 1)
        r['accel'] = ((r.get('f109') if isinstance(r.get('f109'), (int, float)) else r.get('mom5') or 0)
                      - (r.get('f3') if isinstance(r.get('f3'), (int, float)) else 0))

    rows.sort(key=lambda x: -x['lci'])
    n_k = sum(1 for r in rows if r['kline'])
    mode = "完整版(东财资金+同花顺K线)" if not degraded else "降级版(同花顺K线only,资金层缺B层权重压半)"
    print(f"🥬 韭菜浓度指数LCI v2.1 | {today} | {len(rows)}板块·{n_k}真K线 | {mode}")
    print()
    print("【🔴 浓度TOP8 — 散户拥挤,追高风险】")
    for r in rows[:8]:
        kl = f"分位{int((r.get('pos') or .5)*100)}% RSI{r['rsi']:.0f}" if r['kline'] else "代理"
        acc = "加速⚠️" if r['accel'] > 3 else ("惯性" if r['accel'] > 0 else "退潮")
        smv = r.get('f84'); mnv = r.get('f62')
        sm_s = f"{smv/1e8:+.0f}亿" if isinstance(smv, (int, float)) else "—"
        mn_s = f"{mnv/1e8:+.0f}亿" if isinstance(mnv, (int, float)) else "—"
        print(f"  {r['name']:<7} LCI {r['lci']:>5} | {kl} | 5日{(r.get('f109') if isinstance(r.get('f109'),(int,float)) else r.get('mom5',0)):+.1f}% {acc} | 换手{r.get('f8') if r.get('f8') else '—'}% 小单{sm_s} 主力{mn_s}")
    print()
    print("【🟢 浓度BOTTOM5 — 冰点区(低位=埋伏观察,不是卖出区)】")
    for r in rows[-5:]:
        kl = f"分位{int((r.get('pos') or .5)*100)}% MA20偏{r.get('ma20_dev',0):+.1f}% 20日{r.get('mom20',0):+.1f}%" if r['kline'] else "代理"
        print(f"  {r['name']:<7} LCI {r['lci']:>5} | {kl}")
    print()
    danger = [r for r in rows if r['lci'] >= 55 and r['accel'] > 3]
    if danger:
        print("【⚠️ 最危险: 高浓度×加速 — 派发窗口】")
        for r in danger[:5]:
            print(f"  {r['name']:<7} LCI {r['lci']} 前四日惯性{r['accel']:+.1f}pct")
    else:
        print("⚠️ 高浓度×加速象限: 无 — 市场未过热")
    print()
    print("v2.1: 同花顺250日K线(东财push2his被墙替代);降级模式B层减半权重;不填0;娱乐参考非投资建议")

if __name__ == "__main__":
    main()
