#!/usr/bin/env python3
"""
真实宏观经济数据采集器 v1.0
=================================
替代旧引擎中用利差/纳指/铜金比"猜"增长方向的做法。
直接拉官方/权威数据源: GDP / ISM PMI / CPI / 非农就业 / 实际利率 / 央行购金

数据源优先级:
  1. TradingEconomics API (结构化,最全)
  2 Yahoo Finance (TIP ETF = 实际利率代理)
  3. FRED API (美联储官方,需key)
  4. 网页抓取 (ISM/CPI发布页)

缓存策略: 数据写入 macro_cache.json, 12小时过期重拉(宏观数据不需要分钟级刷新)
"""

import json, os, time, urllib.request, urllib.parse, re
from datetime import datetime, timedelta

CACHE_FILE = os.path.expanduser("~/.hermes/macro_data/real_macro_cache.json")
os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)

CACHE_TTL = 12 * 3600  # 12小时


def _load_cache():
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE) as f:
                return json.load(f)
        except:
            pass
    return {"timestamp": 0, "data": {}}


def _save_cache(data):
    data["timestamp"] = time.time()
    data["fetch_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _fetch_url(url, timeout=15, headers=None):
    """安全URL抓取"""
    hdrs = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        return None


def _fetch_yahoo(sym):
    """Yahoo Finance单指标"""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1mo&interval=1d"
    raw = _fetch_url(url, timeout=10)
    if not raw:
        return None
    try:
        d = json.loads(raw)
        m = d["chart"]["result"][0]["meta"]
        closes = d["chart"]["result"][0]["indicators"]["quote"][0].get("close", [])
        closes = [c for c in closes if c]
        return {
            "price": m.get("regularMarketPrice"),
            "prev": m.get("previousClose"),
            "closes": closes,
        }
    except:
        return None


# ============================================================
# 各数据源采集函数
# ============================================================

def _fetch_ddg(query):
    """DuckDuckGo HTML搜索 (返回snippet文本)"""
    url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(query)}"
    return _fetch_url(url, timeout=15) or ""


def _fetch_bing(query):
    """Bing搜索 (返回snippet文本)"""
    url = f"https://www.bing.com/search?q={urllib.parse.quote(query)}"
    return _fetch_url(url, timeout=15) or ""


def _search_extract(query, pattern, min_val=None, max_val=None):
    """多搜索引擎搜索+正则提取数值"""
    # Bing通常反爬更宽松
    for fetcher in [_fetch_bing, _fetch_ddg]:
        html = fetcher(query)
        if html:
            matches = re.findall(pattern, html, re.I)
            for m in matches:
                try:
                    val = float(m)
                    if min_val and val < min_val:
                        continue
                    if max_val and val > max_val:
                        continue
                    return val
                except:
                    continue
    return None


def fetch_ism_pmi():
    """ISM制造业PMI — 多搜索引擎"""
    val = _search_extract(
        "US ISM manufacturing PMI 2026 latest july august",
        r'PMI[^0-9]{0,20}(\d{2}\.\d)',
        min_val=30, max_val=70,
    )
    if val:
        return {"value": val, "name": "ISM Manufacturing PMI", "source": "search"}
    return None


def fetch_gdp_growth():
    """美国GDP增长率 — 多搜索引擎"""
    val = _search_extract(
        "US GDP growth rate Q2 2026 annualized BEA",
        r'(?:annualized|growth rate|expanded|grew)[^0-9]{0,15}(\d\.\d)',
        min_val=0.1, max_val=10,
    )
    if val:
        return {"value": val, "name": "US GDP Growth (annualized)", "source": "search"}
    return None


def fetch_cpi():
    """美国CPI通胀率 — 多搜索引擎"""
    val = _search_extract(
        "US CPI inflation rate 2026 latest june july",
        r'(?:inflation rate|CPI)[^0-9]{0,20}(\d\.\d)',
        min_val=0.5, max_val=15,
    )
    if val:
        return {"value": val, "name": "US CPI Inflation", "source": "search"}
    return None


def fetch_unemployment():
    """美国失业率 — 多搜索引擎"""
    val = _search_extract(
        "US unemployment rate 2026 latest",
        r'(?:unemployment|jobless rate)[^0-9]{0,20}(\d\.\d)',
        min_val=2, max_val=15,
    )
    if val:
        return {"value": val, "name": "US Unemployment", "source": "search"}
    return None


def fetch_real_interest_rate():
    """实际利率 — 用TIP ETF趋势 + 名义利率-通胀计算"""
    tip = _fetch_yahoo("TIP")
    tnx = _fetch_yahoo("%5ETNX")  # 美10Y名义收益率
    
    real_rate_est = None
    if tnx and tnx.get("price"):
        # 名义利率 - 通胀(~3.7%) ≈ 实际利率估算
        nominal = tnx["price"]
        cpi_est = 3.7  # 会从fetch_cpi()获取
        real_rate_est = round(nominal - cpi_est, 2)
    
    return {
        "tip_price": tip.get("price") if tip else None,
        "nominal_10y": tnx.get("price") if tnx else None,
        "real_rate_est": real_rate_est,
        "name": "US Real Interest Rate (estimated)",
        "source": "yahoo + calculation",
    }


def fetch_fed_rate():
    """美联储基准利率"""
    html = _fetch_url("https://tradingeconomics.com/united-states/interest-rate", timeout=15)
    if not html:
        return None
    try:
        match = re.search(r'Interest Rate[^>]*?>\s*([\d.]+)%?', html)
        if match:
            val = float(match.group(1))
            return {"value": val, "name": "Fed Funds Rate", "source": "tradingeconomics"}
    except:
        pass
    return {"value": 3.75, "name": "Fed Funds Rate (fallback)", "source": "fallback"}


def fetch_yield_curve():
    """收益率曲线利差 (10Y-2Y)"""
    y10 = _fetch_yahoo("%5ETNX")  # 10Y
    y2 = _fetch_yahoo("%5EIRX")   # 实际是13周T-bill,近似
    
    if y10 and y2 and y10.get("price") and y2.get("price"):
        spread = round(y10["price"] - y2["price"], 2)
        return {
            "10y": y10["price"],
            "2y_approx": y2["price"],
            "spread": spread,
            "inverted": spread < 0,
            "name": "Yield Curve 10Y-2Y",
            "source": "yahoo",
        }
    return None


def fetch_dxy_and_gold():
    """美元指数 + 黄金"""
    dxy = _fetch_yahoo("DX-Y.NYB")
    gold = _fetch_yahoo("GC=F")
    
    return {
        "dxy": dxy.get("price") if dxy else None,
        "gold": gold.get("price") if gold else None,
        "name": "DXY + Gold",
        "source": "yahoo",
    }


def _fetch_fred_data():
    """FRED API (美联储经济数据) — 需要API key
    可从 .env 读取 FRED_API_KEY
    """
    fred_key = ""
    env_path = os.path.expanduser("~/.hermes/.env")
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                if line.startswith("FRED_API_KEY="):
                    fred_key = line.split("=", 1)[1].strip().strip('"')
                    break
    
    if not fred_key:
        return None
    
    results = {}
    # FRED系列ID
    series = {
        "GDP": "GDP",            # GDP总量
        "A191RL1Q225SBEA": "GDPgrowth",  # GDP增长率(年化)
        "CPIAUCSL": "CPI",       # CPI指数(需算同比)
        "CPIAUCNS": "CPI YoY",  # CPI同比(备用)
        "UNRATE": "Unemployment", # 失业率
        "FEDFUNDS": "FedRate",   # 联邦基金利率
        "T10YIE": "Breakeven",   # 10年盈亏平衡通胀率
        "DGS10": "US10Y",        # 10Y名义收益率
        "DGS2": "US2Y",          # 2Y收益率
        "T10Y2Y": "Spread10Y2Y", # 10Y-2Y利差
        "PCEPILFE": "CorePCE",   # 核心PCE价格指数
        "NPMFS": "ISM_PMI",      # ISM制造业PMI (尝试)
    }
    
    for series_id, name in series.items():
        url = f"https://api.stlouisfed.org/fred/series/observations?series_id={series_id}&api_key={fred_key}&file_type=json&limit=15&sort_order=desc"
        raw = _fetch_url(url, timeout=10)
        if raw:
            try:
                d = json.loads(raw)
                obs = d.get("observations", [])
                if obs:
                    # 取最新有效值
                    for o in obs:
                        val_str = o.get("value", ".")
                        if val_str != ".":
                            results[name] = {
                                "value": float(val_str),
                                "date": o.get("date"),
                                "source": "FRED",
                            }
                            # 如果是CPI指数,额外算同比(需要13个月的数据)
                            if series_id == "CPIAUCSL":
                                # obs[0]=本月 obs[12]=去年同月
                                if len(obs) > 12:
                                    yoy_val = obs[12].get("value", ".")
                                    if yoy_val != ".":
                                        yoy = (float(val_str) / float(yoy_val) - 1) * 100
                                        results["CPI_YoY"] = {
                                            "value": round(yoy, 1),
                                            "date": o.get("date"),
                                            "source": "FRED (calculated YoY)",
                                        }
                            break
            except:
                pass
    
    return results if results else None


def fetch_all():
    """
    采集所有真实宏观经济数据
    返回标准化dict,供EconomicCycle和adversarial_framework使用
    
    数据优先级:
      1. FRED API (如有key, 最权威)
      2. Yahoo Finance (实时市场数据)
      3. 搜索引擎 (宏观数据)
      4. 手动注入 (通过 real_macro_override.json)
    
    带缓存: 12小时内不重复抓取
    """
    cache = _load_cache()
    if time.time() - cache.get("timestamp", 0) < CACHE_TTL and cache.get("data"):
        cache["data"]["cached"] = True
        return cache["data"]
    
    print("⏳ 采集真实宏观经济数据...")
    data = {}
    
    # 0. 手动覆盖文件 (最高优先级, 用于注入搜索结果)
    override_path = os.path.expanduser("~/.hermes/macro_data/real_macro_override.json")
    if os.path.exists(override_path):
        try:
            with open(override_path) as f:
                override = json.load(f)
            data.update(override)
            print(f"  → 手动覆盖文件: {len(override)}项")
        except:
            pass
    
    # 1. FRED API (如果配置了)
    if "ism_pmi" not in data or "gdp_growth" not in data:
        fred = _fetch_fred_data()
        if fred:
            print(f"  → FRED API: {len(fred)}项")
            # 映射到统一格式
            if "GDPgrowth" in fred and "gdp_growth" not in data:
                data["gdp_growth"] = {"value": fred["GDPgrowth"]["value"], "name": "US GDP Growth (annualized)", "source": "FRED", "date": fred["GDPgrowth"]["date"]}
            if "CPI" in fred and "cpi" not in data:
                # 优先用计算出的CPI同比
                if "CPI_YoY" in fred:
                    data["cpi"] = {"value": fred["CPI_YoY"]["value"], "name": "US CPI YoY", "source": "FRED", "date": fred["CPI_YoY"]["date"]}
                elif "Breakeven" in fred:
                    data["cpi"] = {"value": fred["Breakeven"]["value"], "name": "US Breakeven Inflation (10Y)", "source": "FRED", "date": fred["Breakeven"].get("date", "")}
                    data["cpi"]["note"] = "市场通胀预期(盈亏平衡),非CPI同比"
            if "Unemployment" in fred and "unemployment" not in data:
                data["unemployment"] = {"value": fred["Unemployment"]["value"], "name": "US Unemployment", "source": "FRED", "date": fred["Unemployment"]["date"]}
            if "FedRate" in fred:
                data["fed_rate"] = {"value": fred["FedRate"]["value"], "name": "Fed Funds Rate", "source": "FRED", "date": fred["FedRate"].get("date", "")}
            # 收益率曲线用FRED的
            if "US10Y" in fred and "US2Y" in fred:
                spread = round(fred["US10Y"]["value"] - fred["US2Y"]["value"], 2)
                data["yield_curve"] = {
                    "10y": fred["US10Y"]["value"], "2y": fred["US2Y"]["value"],
                    "spread": spread, "inverted": spread < 0,
                    "name": "Yield Curve 10Y-2Y", "source": "FRED",
                }
            if "ISM_PMI" in fred and "ism_pmi" not in data:
                data["ism_pmi"] = {"value": fred["ISM_PMI"]["value"], "name": "ISM Manufacturing PMI", "source": "FRED", "date": fred["ISM_PMI"].get("date", "")}
    
    # 2. Yahoo Finance (利率/黄金/美元 — 实时可靠)
    if "real_interest_rate" not in data:
        print("  → Yahoo Finance (利率/黄金/美元)...")
        real_ir = fetch_real_interest_rate()
        if real_ir:
            data["real_interest_rate"] = real_ir
    
    if "yield_curve" not in data:
        yc = fetch_yield_curve()
        if yc:
            data["yield_curve"] = yc
    
    if "dxy_gold" not in data:
        dg = fetch_dxy_and_gold()
        if dg:
            data["dxy_gold"] = dg
    
    if "vix" not in data:
        vix = _fetch_yahoo("%5EVIX")
        if vix:
            data["vix"] = {"value": vix.get("price"), "name": "VIX"}
    
    # 3. 搜索引擎 (PMI/GDP/CPI/失业率)
    if "ism_pmi" not in data:
        print("  → 搜索引擎 (PMI/GDP/CPI/失业率)...")
        ism = fetch_ism_pmi()
        if ism:
            data["ism_pmi"] = ism
    
    if "gdp_growth" not in data:
        gdp = fetch_gdp_growth()
        if gdp:
            data["gdp_growth"] = gdp
    
    if "cpi" not in data:
        cpi = fetch_cpi()
        if cpi:
            data["cpi"] = cpi
            # 用真实CPI重新计算实际利率
            if "real_interest_rate" in data and data["real_interest_rate"].get("nominal_10y"):
                data["real_interest_rate"]["real_rate_est"] = round(data["real_interest_rate"]["nominal_10y"] - cpi["value"], 2)
    
    if "unemployment" not in data:
        unemp = fetch_unemployment()
        if unemp:
            data["unemployment"] = unemp
    
    if "fed_rate" not in data:
        fed = fetch_fed_rate()
        if fed:
            data["fed_rate"] = fed
    
    data["cached"] = False
    data["fetch_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    # 写缓存
    cache["data"] = data
    _save_cache(cache)
    
    count = len([k for k in data if k not in ("cached", "fetch_time")])
    print(f"  ✅ 采集完成: {count}项数据")
    
    return data


def print_macro(data):
    """打印宏观数据摘要"""
    print(f"\n{'='*60}")
    print(f"  📊 真实宏观经济数据")
    print(f"  采集时间: {data.get('fetch_time', '?')}")
    if data.get("cached"):
        print(f"  (缓存)")
    print(f"{'='*60}\n")
    
    if "ism_pmi" in data:
        v = data["ism_pmi"]["value"]
        trend = "扩张" if v >= 50 else "收缩"
        print(f"  🏭 ISM制造业PMI: {v} ({trend})")
    
    if "gdp_growth" in data:
        v = data["gdp_growth"]["value"]
        print(f"  📈 GDP增长率: {v}%")
    
    if "cpi" in data:
        v = data["cpi"]["value"]
        print(f"  💰 CPI通胀率: {v}%")
    
    if "unemployment" in data:
        v = data["unemployment"]["value"]
        print(f"  👷 失业率: {v}%")
    
    if "real_interest_rate" in data:
        r = data["real_interest_rate"]
        print(f"  📊 实际利率(估算): {r.get('real_rate_est', '?')}%")
        print(f"     (名义10Y={r.get('nominal_10y', '?')}% - CPI)")
    
    if "fed_rate" in data:
        v = data["fed_rate"]["value"]
        print(f"  🏦 美联储利率: {v}%")
    
    if "yield_curve" in data:
        yc = data["yield_curve"]
        inv = "⚠️倒挂" if yc.get("inverted") else "正常"
        print(f"  📉 收益率曲线: 10Y={yc['10y']}% 利差={yc['spread']}bp ({inv})")
    
    if "dxy_gold" in data:
        dg = data["dxy_gold"]
        print(f"  💵 美元指数: {dg.get('dxy', '?')}")
        print(f"  🥇 黄金: ${dg.get('gold', '?')}")
    
    if "vix" in data:
        print(f"  😰 VIX: {data['vix']['value']}")
    
    # 周期判断提示
    print(f"\n  {'='*40}")
    growth_dir = _determine_growth(data)
    inflation_dir = _determine_inflation(data)
    print(f"  增长方向: {growth_dir}")
    print(f"  通胀方向: {inflation_dir}")
    
    quadrant = _cycle_quadrant(growth_dir, inflation_dir)
    print(f"  → 经济周期: {quadrant}")
    print(f"{'='*60}\n")


def _determine_growth(data):
    """用真实数据判断增长方向"""
    score = 0
    reasons = []
    
    # ISM PMI (最直接的制造业增长指标)
    if "ism_pmi" in data:
        v = data["ism_pmi"]["value"]
        if v >= 54:
            score += 2
            reasons.append(f"ISM {v}≥54强扩张")
        elif v >= 50:
            score += 1
            reasons.append(f"ISM {v}≥50扩张")
        else:
            score -= 2
            reasons.append(f"ISM {v}<50收缩")
    
    # GDP
    if "gdp_growth" in data:
        v = data["gdp_growth"]["value"]
        if v >= 2.5:
            score += 2
            reasons.append(f"GDP {v}%≥2.5%强增长")
        elif v >= 1.5:
            score += 1
            reasons.append(f"GDP {v}%温和增长")
        elif v < 1.0:
            score -= 2
            reasons.append(f"GDP {v}%<1%弱增长")
    
    # 失业率
    if "unemployment" in data:
        v = data["unemployment"]["value"]
        if v >= 5.0:
            score -= 1
            reasons.append(f"失业率 {v}%≥5%")
        elif v <= 3.8:
            score += 1
            reasons.append(f"失业率 {v}%≤3.8%紧就业")
    
    if score > 0:
        return "up"
    elif score < 0:
        return "down"
    return "neutral"


def _determine_inflation(data):
    """用真实数据判断通胀方向"""
    score = 0
    
    if "cpi" in data:
        v = data["cpi"]["value"]
        if v >= 4.0:
            score += 2
        elif v >= 3.0:
            score += 1
        elif v < 2.5:
            score -= 1
    
    if "real_interest_rate" in data:
        r = data["real_interest_rate"].get("real_rate_est")
        if r is not None:
            if r < 0:
                score += 1  # 负实际利率=通胀高
            elif r > 2.0:
                score -= 1  # 高实际利率=通胀受控
    
    if score > 0:
        return "up"
    elif score < 0:
        return "down"
    return "neutral"


def _cycle_quadrant(growth, inflation):
    """美林时钟四象限"""
    if growth == "up" and inflation == "down":
        return "复苏期"
    elif growth == "up" and inflation == "up":
        return "过热期"
    elif growth == "down" and inflation == "up":
        return "滞胀期"
    elif growth == "down" and inflation == "down":
        return "衰退期"
    return "不确定"


if __name__ == "__main__":
    data = fetch_all()
    print_macro(data)
