#!/usr/bin/env python3
"""ReAct验证脚本: 拉取SOX/科创50/VIX数据做交叉验证"""
import json, urllib.request, sys

def yahoo_chart(symbol, range_="6mo"):
    url = f"https://query2.finance.yahoo.com/v8/finance/chart/{symbol}?range={range_}&interval=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read())

def calc_rsi(closes, period=14):
    if len(closes) < period + 1:
        return None
    deltas = [closes[i] - closes[i-1] for i in range(1, len(closes))]
    gains = sum(d for d in deltas[-period:] if d > 0) / period
    losses = sum(-d for d in deltas[-period:] if d < 0) / period
    if losses == 0:
        return 100
    return 100 - 100 / (1 + gains/losses)

try:
    # SOX
    sox = yahoo_chart("%5ESOX")
    sox_meta = sox['chart']['result'][0]['meta']
    sox_closes = [c for c in sox['chart']['result'][0]['indicators']['quote'][0]['close'] if c is not None]
    sox_cur = sox_meta['regularMarketPrice']
    sox_52h = sox_meta['fiftyTwoWeekHigh']
    sox_52l = sox_meta['fiftyTwoWeekLow']
    sox_from_low = (sox_cur / sox_52l - 1) * 100
    print(f"SOX: {sox_cur:.2f} | 52H={sox_52h:.2f} 52L={sox_52l:.2f} | 距52低={sox_from_low:.1f}% | n={len(sox_closes)}d")
except Exception as e:
    print(f"SOX: fetch error {e}")

try:
    # 科创50 via Yahoo (000688.SS)
    kc50 = yahoo_chart("000688.SS")
    kc_meta = kc50['chart']['result'][0]['meta']
    kc_closes = [c for c in kc50['chart']['result'][0]['indicators']['quote'][0]['close'] if c is not None]
    kc_cur = kc_meta['regularMarketPrice']
    kc_52h = kc_meta['fiftyTwoWeekHigh']
    kc_52l = kc_meta['fiftyTwoWeekLow']
    kc_rsi = calc_rsi(kc_closes)
    kc_from_low = (kc_cur / kc_52l - 1) * 100
    kc_from_high = (kc_cur / kc_52h - 1) * 100
    print(f"科创50: {kc_cur:.2f} | 52H={kc_52h:.2f} 52L={kc_52l:.2f} | 距52低={kc_from_low:.1f}% 距52高={kc_from_high:.1f}% | RSI14={kc_rsi:.1f} | n={len(kc_closes)}d")
except Exception as e:
    print(f"科创50: fetch error {e}")

try:
    vix = yahoo_chart("%5EVIX", "3mo")
    vix_cur = vix['chart']['result'][0]['meta']['regularMarketPrice']
    print(f"VIX: {vix_cur:.2f}")
except Exception as e:
    print(f"VIX: fetch error {e}")

try:
    # SOX vs 科创50 correlation (120d rolling)
    sox_c = sox_closes[-120:] if len(sox_closes) >= 120 else sox_closes[-60:]
    kc_c = kc_closes[-120:] if len(kc_closes) >= 120 else kc_closes[-60:]
    
    min_len = min(len(sox_c), len(kc_c))
    sox_c = sox_c[-min_len:]
    kc_c = kc_c[-min_len:]
    
    # Pearson correlation
    n = len(sox_c)
    sx = sum(sox_c)
    sy = sum(kc_c)
    sxy = sum(x*y for x,y in zip(sox_c, kc_c))
    sx2 = sum(x*x for x in sox_c)
    sy2 = sum(y*y for y in kc_c)
    
    r = (n*sxy - sx*sy) / ((n*sx2 - sx*sx)**0.5 * (n*sy2 - sy*sy)**0.5)
    
    # Also check 60d and 20d
    for w, name in [(60, '60d'), (20, '20d')]:
        if min_len >= w:
            s = sox_c[-w:]
            k = kc_c[-w:]
            n2 = len(s)
            sx = sum(s); sy = sum(k)
            sxy = sum(x*y for x,y in zip(s,k))
            sx2 = sum(x*x for x in s); sy2 = sum(y*y for y in k)
            r2 = (n2*sxy - sx*sy) / ((n2*sx2 - sx*sx)**0.5 * (n2*sy2 - sy*sy)**0.5)
            print(f"SOX-科创50 {name}相关性: {r2:.3f}")
    
    print(f"SOX-科创50 {min_len}d相关性: {r:.3f}")
    
except Exception as e:
    print(f"Correlation calc error: {e}")
