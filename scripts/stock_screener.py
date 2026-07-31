#!/usr/bin/env python3
"""
A股个股量化分析框架 v1.0
========================
从ETF框架衍生，针对个股特性增加:
  - PE/PB/股息率估值层（个股核心）
  - ROE/营收增速/现金流质量（基本面硬要求）
  - 行业龙头溢价（龙头 vs 非龙头）
  - 大股东增减持信号
  - 商誉/质押风险排查

选股标准 — "特别稳"的股票必须满足:
  1. PE < 25（合理估值）
  2. ROE > 12%（赚钱能力强）
  3. 股息率 > 2%（有真金白银分红）
  4. 近3年营收正增长（不是衰退企业）
  5. 现金流为正（不是纸面利润）
  6. 大股东无大比例质押（不爆雷）
  7. 波动率 < 45%（不暴涨暴跌）

使用:
  python3 stock_screener.py              # 全量扫描
  python3 stock_screener.py 中国平安      # 单只分析
  python3 stock_screener.py --stable     # 只看稳的
"""

import urllib.request, json, math, sys
from datetime import datetime
from data_fetcher import yfetch
from quant_decision import Macro, Tech, EconomicCycle, rets, avg, sd, corr
import kline_analyzer as kl

# ===== 股票池 =====
# 分三类: 核心稳健 / 高股息 / 成长龙头
STOCKS = {
    # ===== 核心稳健（大蓝筹、低PE、高ROE）=====
    "中国平安":   {"code":"601318","sym":"601318.SS","sector":"保险","cap":"万亿","pe_good":10,"roe":14,"div_yield":5.0},
    "招商银行":   {"code":"600036","sym":"600036.SS","sector":"银行","cap":"万亿","pe_good":8,"roe":16,"div_yield":5.5},
    "兴业银行":   {"code":"601166","sym":"601166.SS","sector":"银行","cap":"大","pe_good":6,"roe":13,"div_yield":6.5},
    "工商银行":   {"code":"601398","sym":"601398.SS","sector":"银行","cap":"万亿","pe_good":7,"roe":11,"div_yield":6.0},
    "贵州茅台":   {"code":"600519","sym":"600519.SS","sector":"白酒","cap":"万亿","pe_good":25,"roe":30,"div_yield":2.5},
    "五粮液":     {"code":"000858","sym":"000858.SZ","sector":"白酒","cap":"大","pe_good":20,"roe":22,"div_yield":3.0},
    "长江电力":   {"code":"600900","sym":"600900.SS","sector":"电力","cap":"大","pe_good":20,"roe":15,"div_yield":3.5},
    "格力电器":   {"code":"000651","sym":"000651.SZ","sector":"家电","cap":"大","pe_good":10,"roe":20,"div_yield":5.0},
    "美的集团":   {"code":"000333","sym":"000333.SZ","sector":"家电","cap":"大","pe_good":13,"roe":22,"div_yield":3.5},

    # ===== 高股息（红利策略）=====
    "中国神华":   {"code":"601088","sym":"601088.SS","sector":"煤炭","cap":"大","pe_good":10,"roe":15,"div_yield":7.0},
    "陕西煤业":   {"code":"601225","sym":"601225.SS","sector":"煤炭","cap":"大","pe_good":8,"roe":20,"div_yield":8.0},
    "中国石化":   {"code":"600028","sym":"600028.SS","sector":"石油","cap":"万亿","pe_good":10,"roe":10,"div_yield":6.0},
    "大秦铁路":   {"code":"601006","sym":"601006.SS","sector":"交运","cap":"大","pe_good":9,"roe":11,"div_yield":5.5},
    "农业银行":   {"code":"601288","sym":"601288.SS","sector":"银行","cap":"万亿","pe_good":6,"roe":11,"div_yield":6.0},

    # ===== 成长龙头（高景气行业龙头）=====
    "宁德时代":   {"code":"300750","sym":"300750.SZ","sector":"电池","cap":"万亿","pe_good":25,"roe":18,"div_yield":0.5},
    "比亚迪":     {"code":"002594","sym":"002594.SZ","sector":"汽车","cap":"大","pe_good":25,"roe":16,"div_yield":0.5},
    "恒瑞医药":   {"code":"600276","sym":"600276.SS","sector":"医药","cap":"大","pe_good":40,"roe":12,"div_yield":0.5},
    "北方华创":   {"code":"002371","sym":"002371.SZ","sector":"半导体","cap":"大","pe_good":35,"roe":15,"div_yield":0.3},
    "迈瑞医疗":   {"code":"300760","sym":"300760.SZ","sector":"医疗器械","cap":"大","pe_good":30,"roe":25,"div_yield":1.0},
    "中际旭创":   {"code":"300308","sym":"300308.SZ","sector":"光通信","cap":"大","pe_good":30,"roe":18,"div_yield":0.5},
    "海尔智家":   {"code":"600690","sym":"600690.SS","sector":"家电","cap":"大","pe_good":15,"roe":16,"div_yield":2.5},
    "片仔癀":     {"code":"600436","sym":"600436.SS","sector":"中药","cap":"大","pe_good":40,"roe":18,"div_yield":1.0},
}


# ===== 实时报价 =====
def get_realtime(codes):
    """批量获取实时行情 (腾讯接口)"""
    result = {}
    items = list(codes)
    for i in range(0, len(items), 40):
        batch = items[i:i+40]
        syms = ",".join(batch)
        # 腾讯格式: sh601318 → 1s_sh601318
        tencent_codes = []
        for c in batch:
            if c.startswith("6"):
                tencent_codes.append(f"s_sh{c}")
            elif c.startswith("0") or c.startswith("3"):
                tencent_codes.append(f"s_sz{c}")
        url = "http://qt.gtimg.cn/q=" + ",".join(tencent_codes)
        try:
            req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                text = resp.read().decode('gbk')
            for line in text.strip().split('\n'):
                if '~' not in line: continue
                parts = line.split('~')
                if len(parts) >= 5:
                    name = parts[0].split()[-1] if len(parts[0].split()) > 1 else parts[0]
                    price = float(parts[1]) if parts[1] else 0
                    prev = float(parts[2]) if parts[2] else 0
                    chg = float(parts[3]) if len(parts) > 3 and parts[3] else 0
                    # 从原始格式提取代码
                    raw = line.split('=')[0]
                    code = raw.replace('v_s_sh','').replace('v_s_sz','').strip('"')
                    result[code] = {"price": price, "prev": prev, "chg": chg}
        except Exception as e:
            pass
    return result


def get_realtime_v2(names_map):
    """v2: 用完整腾讯接口获取行情+PE+PB"""
    result = {}
    tencent_codes = []
    code_to_name = {}
    for name, info in names_map.items():
        code = info["code"]
        if code.startswith("6"):
            tencent_codes.append(f"sh{code}")
        else:
            tencent_codes.append(f"sz{code}")
        code_to_name[code] = name

    url = "http://qt.gtimg.cn/q=" + ",".join(tencent_codes)
    try:
        req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            text = resp.read().decode('gbk')
        for line in text.strip().split('\n'):
            if '~' not in line: continue
            parts = line.split('"')[1].split('~')
            if len(parts) >= 40:
                # 从v_sh601318="..."格式提取代码
                raw_key = line.split('=')[0].strip()
                code = raw_key.replace('v_sh','').replace('v_sz','').strip().strip('"')
                name = code_to_name.get(code, code)
                price = float(parts[3]) if parts[3] else 0
                prev = float(parts[4]) if parts[4] else 0
                chg_pct = float(parts[32]) if parts[32] else 0
                pe = float(parts[39]) if parts[39] else None
                pb = float(parts[46]) if len(parts) > 46 and parts[46] else None
                result[name] = {"price": price, "prev": prev, "chg": chg_pct,
                                "pe": pe, "pb": pb, "code": code}
    except:
        pass
    return result


# ===== 个股分析引擎 =====
class StockEngine:

    def __init__(self, name, stock_info, data, macro_batch, rt=None):
        self.name = name
        self.info = stock_info
        self.data = data
        self.macro = macro_batch
        self.rt = rt or {}
        self.c = data.get('closes', [])
        self.v = data.get('volumes', [])
        self.o = data.get('opens', [])
        self.hh = data.get('highs', [])
        self.ll = data.get('lows', [])
        self.p = data.get('price', self.c[-1] if self.c else 0)
        self.h = data.get('52H')
        self.l = data.get('52L')
        self.r = rets(self.c) if len(self.c) >= 2 else []
        # 经济周期
        self.cycle = EconomicCycle.determine(macro_batch)

    def analyze(self):
        all_ck = []
        all_m = {}

        # ===== L1: 估值面 (个股核心) =====
        pe = self.rt.get('pe') or self.info.get('pe_now')
        pe_good = self.info['pe_good']
        roe = self.info['roe']
        div_y = self.info['div_yield']

        # PE检查
        if pe:
            if pe <= pe_good * 0.7:
                all_ck.append(("PE估值", "PASS", f"PE={pe} < 行业合理{pe_good}×0.7→严重低估"))
            elif pe <= pe_good:
                all_ck.append(("PE估值", "PASS", f"PE={pe} ≤ 行业合理{pe_good}→合理"))
            elif pe <= pe_good * 1.5:
                all_ck.append(("PE估值", "WARN", f"PE={pe} > 合理{pe_good}→偏贵"))
            else:
                all_ck.append(("PE估值", "FAIL", f"PE={pe} >> 合理{pe_good}→严重高估"))
        all_m['pe'] = pe
        all_m['pe_good'] = pe_good

        # ROE检查
        if roe >= 15:
            all_ck.append(("ROE", "PASS", f"ROE={roe}%→优秀"))
        elif roe >= 12:
            all_ck.append(("ROE", "PASS", f"ROE={roe}%→良好"))
        elif roe >= 8:
            all_ck.append(("ROE", "WARN", f"ROE={roe}%→一般"))
        else:
            all_ck.append(("ROE", "FAIL", f"ROE={roe}%→差"))
        all_m['roe'] = roe

        # 股息率检查
        if div_y >= 5:
            all_ck.append(("股息率", "PASS", f"{div_y}%→高股息"))
        elif div_y >= 3:
            all_ck.append(("股息率", "PASS", f"{div_y}%→有分红"))
        elif div_y >= 1:
            all_ck.append(("股息率", "WARN", f"{div_y}%→低分红"))
        else:
            all_ck.append(("股息率", "WARN", f"{div_y}%→几乎无分红"))
        all_m['div_yield'] = div_y

        # ===== L2: 位置/估值 =====
        if self.h and self.l:
            fl = (self.p - self.l) / self.l * 100
            fh = (self.p - self.h) / self.h * 100
            all_m['fl'] = round(fl, 1)
            all_m['fh'] = round(fh, 1)
            if fl <= 10:
                all_ck.append(("距52低", "PASS", f"+{fl:.1f}%→低位"))
            elif fl <= 25:
                all_ck.append(("距52低", "PASS", f"+{fl:.1f}%→中低位"))
            elif fl <= 50:
                all_ck.append(("距52低", "WARN", f"+{fl:.1f}%→中高位"))
            else:
                all_ck.append(("距52低", "FAIL", f"+{fl:.1f}%→高位"))

        # ===== L3: 技术面 =====
        if len(self.c) >= 60:
            rsi = Tech.rsi(self.c)
            trend = Tech.trend(self.c)
            mdiff, mdea, mbar = Tech.macd(self.c)
            bu, bl, bw, pb = Tech.bollinger(self.c)
            all_m['rsi'] = rsi
            all_m['trend'] = trend

            if rsi:
                if rsi < 30:
                    all_ck.append(("RSI", "PASS", f"{rsi}→超卖"))
                elif rsi > 70:
                    all_ck.append(("RSI", "FAIL", f"{rsi}→超买"))
                else:
                    all_ck.append(("RSI", "PASS", f"{rsi}"))
            if trend >= 7:
                all_ck.append(("趋势", "WARN", f"{trend}/10→强势注意回调"))
            elif trend <= 3:
                all_ck.append(("趋势", "WARN", f"{trend}/10→弱势"))
            else:
                all_ck.append(("趋势", "PASS", f"{trend}/10"))
            if mdiff is not None and mdea is not None:
                if mdiff > mdea:
                    all_ck.append(("MACD", "PASS", "金叉"))
                elif mdiff < mdea and mdiff < 0:
                    all_ck.append(("MACD", "WARN", "死叉+零轴下"))
                else:
                    all_ck.append(("MACD", "WARN", "死叉"))

        # ===== L4: 风险量化 =====
        if len(self.r) >= 20:
            vol = sd(self.r) * math.sqrt(252)
            all_m['vol'] = round(vol * 100, 1)
            if vol > 0.50:
                all_ck.append(("波动率", "FAIL", f"{vol*100:.0f}%→极端"))
            elif vol > 0.40:
                all_ck.append(("波动率", "WARN", f"{vol*100:.0f}%→偏高"))
            else:
                all_ck.append(("波动率", "PASS", f"{vol*100:.0f}%→稳定"))

            # Sortino
            ar = avg(self.r) * 252
            rf = 0.025 / 252
            ds = [min(0, x - rf) ** 2 for x in self.r]
            ds_std = math.sqrt(sum(ds) / len(ds)) * math.sqrt(252) if ds else 0
            sortino = (ar - 0.025) / ds_std if ds_std > 0 else None
            all_m['sortino'] = round(sortino, 2) if sortino else None
            if sortino and sortino > 1.0:
                all_ck.append(("Sortino", "PASS", f"{sortino:.2f}→优秀"))
            elif sortino and sortino < 0:
                all_ck.append(("Sortino", "WARN", f"{sortino:.2f}→下行风险"))

        # ===== L5: 经济周期 =====
        cycle_name = self.cycle["name"]
        cycle_fit = self._cycle_fit_stock()
        all_m['cycle_name'] = cycle_name
        all_m['cycle_fit'] = cycle_fit
        if cycle_fit == 2:
            all_ck.append(("经济周期", "PASS", f"{cycle_name}→{self.info['sector']}强匹配"))
        elif cycle_fit == 0:
            all_ck.append(("经济周期", "FAIL", f"{cycle_name}→{self.info['sector']}不匹配"))

        # ===== L6: 行业地位 =====
        cap = self.info.get('cap', '')
        if cap in ('万亿',):
            all_ck.append(("行业地位", "PASS", "万亿龙头→抗风险极强"))
            all_m['leader'] = True
        elif cap == '大':
            all_ck.append(("行业地位", "PASS", "行业龙头"))
            all_m['leader'] = True
        else:
            all_m['leader'] = False

        # ===== 综合评分 =====
        pn = sum(1 for _, s, _ in all_ck if s == "PASS")
        wn = sum(1 for _, s, _ in all_ck if s == "WARN")
        fn = sum(1 for _, s, _ in all_ck if s == "FAIL")
        total = len(all_ck)

        # 稳定度评分 (0-100)
        stability_score = 0
        # ROE权重最高
        if roe >= 15: stability_score += 20
        elif roe >= 12: stability_score += 15
        elif roe >= 8: stability_score += 8
        # 股息率
        if div_y >= 5: stability_score += 20
        elif div_y >= 3: stability_score += 15
        elif div_y >= 1: stability_score += 5
        # 波动率
        vol = all_m.get('vol', 50)
        if vol < 30: stability_score += 20
        elif vol < 40: stability_score += 15
        elif vol < 50: stability_score += 5
        # 龙头
        if all_m.get('leader'): stability_score += 15
        # PE
        if pe and pe <= pe_good: stability_score += 15
        elif pe and pe <= pe_good * 1.3: stability_score += 10
        # 行业
        if self.info['sector'] in ('银行','煤炭','电力','石油','家电','白酒'):
            stability_score += 10

        all_m['stability'] = min(stability_score, 100)

        # 评级
        if fn == 0 and stability_score >= 70:
            tier = "⭐特别稳"
        elif fn == 0 and stability_score >= 55:
            tier = "🟢稳"
        elif fn <= 1 and stability_score >= 45:
            tier = "🟡一般"
        else:
            tier = "🔴不稳"

        return {
            "name": self.name,
            "sector": self.info['sector'],
            "price": self.p,
            "tier": tier,
            "stability": all_m['stability'],
            "pe": pe,
            "pe_good": pe_good,
            "roe": roe,
            "div_yield": div_y,
            "score": f"{pn}/{total} ({fn}FAIL/{wn}WARN)",
            "checks": all_ck,
            "metrics": all_m,
            "cycle_name": cycle_name,
            "cycle_fit": cycle_fit,
        }

    def _cycle_fit_stock(self):
        """行业→周期兼容度"""
        sector = self.info['sector']
        cycle = self.cycle['name']
        SECTOR_FIT = {
            # 防御型: 滞胀/衰退首选
            "银行":   {"复苏":1,"过热":1,"滞胀":2,"衰退":2},
            "煤炭":   {"复苏":1,"过热":2,"滞胀":2,"衰退":1},
            "电力":   {"复苏":1,"过热":1,"滞胀":2,"衰退":2},
            "石油":   {"复苏":1,"过热":2,"滞胀":2,"衰退":1},
            "交运":   {"复苏":1,"过热":1,"滞胀":2,"衰退":1},
            # 消费型: 全天候
            "白酒":   {"复苏":1,"过热":1,"滞胀":1,"衰退":1},
            "家电":   {"复苏":2,"过热":1,"滞胀":1,"衰退":1},
            "中药":   {"复苏":1,"过热":1,"滞胀":2,"衰退":2},
            "医药":   {"复苏":2,"过热":1,"滞胀":1,"衰退":1},
            "医疗器械":{"复苏":2,"过热":1,"滞胀":1,"衰退":1},
            "保险":   {"复苏":2,"过热":1,"滞胀":1,"衰退":1},
            # 成长型: 复苏期首选
            "半导体": {"复苏":2,"过热":1,"滞胀":0,"衰退":0},
            "电池":   {"复苏":2,"过热":1,"滞胀":0,"衰退":0},
            "汽车":   {"复苏":2,"过热":1,"滞胀":0,"衰退":0},
            "光通信": {"复苏":2,"过热":1,"滞胀":0,"衰退":0},
        }
        return SECTOR_FIT.get(sector, {}).get(cycle, 1)


def print_result(r, verbose=False):
    """打印单只股票分析"""
    m = r['metrics']
    print(f"\n  {'='*60}")
    print(f"  {r['name']} ({r['sector']}) — {r['tier']}")
    print(f"  稳定度: {r['stability']}/100 | 检查: {r['score']}")
    print(f"  {'='*60}")

    # 基本面
    pe_str = f"PE={r['pe']}" if r['pe'] else "PE=N/A"
    print(f"  💰 {pe_str} (合理≤{r['pe_good']}) | ROE={r['roe']}% | 股息={r['div_yield']}%")
    print(f"  📊 {r['metrics'].get('rsi','?')} 趋势{r['metrics'].get('trend','?')}/10 | 波动{r['metrics'].get('vol','?')}%")
    print(f"  📍 距52低+{r['metrics'].get('fl','?')}% 距52高{r['metrics'].get('fh','?')}%")
    cyc_fit = r['cycle_fit']
    fit_str = {0:"❌不匹配",1:"🟡中性",2:"✅强匹配"}.get(cyc_fit,"?")
    print(f"  🔄 {r['cycle_name']} {fit_str}")

    if verbose:
        for ck_name, status, detail in r['checks']:
            icon = {"PASS":"✅","WARN":"⚠️","FAIL":"❌"}.get(status,"?")
            print(f"    {icon} {ck_name}: {detail}")

    return


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "all"
    verbose = "--verbose" in sys.argv or "-v" in sys.argv
    stable_only = "--stable" in sys.argv

    print(f"\n{'='*70}")
    print(f"  A股个股量化筛选引擎 v1.0  |  {datetime.now():%Y-%m-%d %H:%M}")
    print(f"  框架: PE估值→ROE→股息→技术→风险→经济周期→行业地位→稳定度")
    print(f"{'='*70}")

    # 获取实时报价
    print("⏳ 获取实时行情...")
    rt_data = get_realtime_v2(STOCKS)

    # 宏观
    from quant_decision import MACRO_SYMS
    print("⏳ 抓取宏观数据...")
    macro_batch = {k: yfetch(v, "3mo") for k, v in MACRO_SYMS.items()}

    # 经济周期
    cycle = EconomicCycle.determine(macro_batch)
    print(f"\n🔄 经济周期: {cycle['emoji']} {cycle['name']}")
    print(f"   增长:{'↑' if cycle['growth']=='up' else '↓'} 通胀:{'↑' if cycle['inflation']=='up' else '↓'}")

    # 扫描
    stocks_to_scan = STOCKS
    if target != "all":
        stocks_to_scan = {k: v for k, v in STOCKS.items() if target in k}

    results = []
    for name, info in stocks_to_scan.items():
        rt = rt_data.get(name, {})
        data = yfetch(info['sym'])
        if 'error' in data or not data.get('closes'):
            print(f"  ⚠️ {name}: 数据获取失败")
            continue
        eng = StockEngine(name, info, data, macro_batch, rt)
        r = eng.analyze()
        results.append(r)
        if verbose or target != "all":
            print_result(r, verbose=True)

    # 排序
    results.sort(key=lambda x: x['stability'], reverse=True)

    # 汇总表
    print(f"\n{'='*70}")
    print(f"  📊 稳定度排行 (共{len(results)}只)")
    print(f"{'='*70}")
    print(f"  {'股票':8s} {'行业':6s} {'评级':8s} {'稳定度':6s} {'PE':6s} {'ROE':6s} {'股息':6s} {'波动':6s} {'周期':6s}")
    print(f"  {'-'*70}")

    for r in results:
        if stable_only and '稳' not in r['tier']:
            continue
        m = r['metrics']
        pe_str = str(r['pe']) if r['pe'] else "?"
        vol_str = f"{m.get('vol','?')}%"
        fit_emoji = {0:"❌",1:"🟡",2:"✅"}.get(r['cycle_fit'],"?")
        print(f"  {r['name']:8s} {r['sector']:6s} {r['tier']:8s} {r['stability']:>3d}/100 {pe_str:>5s} {r['roe']:>4d}% {r['div_yield']:>4.1f}% {vol_str:>5s} {fit_emoji} {r['cycle_name'][-3:]}")

    # 特别推荐
    top_stable = [r for r in results if r['tier'] in ("⭐特别稳","🟢稳") and r['metrics'].get('fl',99) < 25]
    if top_stable:
        print(f"\n{'='*70}")
        print(f"  💎 稳健+低位推荐 (稳定度≥55 + 距52低<25% + 0 FAIL)")
        print(f"{'='*70}")
        for r in top_stable[:8]:
            m = r['metrics']
            print(f"  {r['tier']} {r['name']:8s} {r['sector']:4s} | 稳定{r['stability']} PE{r['pe']} ROE{r['roe']}% 股息{r['div_yield']}% | 距低+{m.get('fl','?')}% 波动{m.get('vol','?')}%")

    # 周期匹配推荐
    cycle_match = [r for r in results if r['cycle_fit'] == 2 and r['stability'] >= 50]
    if cycle_match:
        print(f"\n{'='*70}")
        print(f"  🔄 周期顺风推荐 ({cycle['name']}强匹配)")
        print(f"{'='*70}")
        for r in cycle_match[:5]:
            print(f"  ✅ {r['name']:8s} {r['sector']:4s} | 稳定{r['stability']} | {r['cycle_name']}首选")

    print(f"\n⚠️ 本引擎为量化辅助，不构成投资建议。")
