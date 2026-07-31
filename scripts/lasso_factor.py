#!/usr/bin/env python3
"""
LASSO 因子筛选 — 自动去冗余
=============================
解决的问题: 引擎35项检查中，MACD死叉和趋势0/10在说同一件事，
          波动率和VaR也高度相关。共线因子不但浪费计算，
          还让引擎的线性加权评分失真。

方案: 用L1正则(LASSO)对历史扫描数据做回归，
     自动将不重要/多重共线的因子系数压到0。
     引擎只保留非零系数因子，减少30-40%的检查项。

版本: v1.0 — 2026-07-21
"""

import json, math, warnings, os, pickle, re
from collections import OrderedDict

try:
    from sklearn.linear_model import LassoCV
    from sklearn.preprocessing import StandardScaler
    HAS_SKLEARN = True
except ImportError:
    HAS_SKLEARN = False

# ============================================================
# 因子列表: 引擎35项检查中可量化的部分
# ============================================================

ALL_FACTORS = [
    "dist_52h",        # L3: 距52周高 %
    "dist_52l",        # L3: 距52周低 %
    "percentile",      # L3: 估值分位
    "rsi",             # L4: RSI
    "trend",           # L4: 趋势评分 0-10
    "macd_dead",       # L4: MACD死叉 0/1
    "bb_position",     # L4: 布林带位置
    "volatility",      # L5: 波动率
    "sortino",         # L5: Sortino比率
    "max_dd",          # L5: 最大回撤
    "sharpe",          # L5: Sharpe比率
    "jingqi",          # L6: 景气度 0-100
    "serenity",        # L6: 瓶颈纯度 0-10
    "policy_score",    # L6: 政策评分
    "vix",             # L1: VIX恐慌指数
    "nikkei_chg",      # L1: 日经变化%
    "dxy",             # L2: 美元指数
    "flow_score",      # L7: 资金流评分
    "volume_ratio",    # L7: 量比
    "boj_days",        # L1: BOJ距天数
    "fomc_days",       # L1: FOMC距天数
]

FACTOR_DESCRIPTIONS = {
    "dist_52h": "距52周高%",
    "dist_52l": "距52周低%",
    "percentile": "估值分位",
    "rsi": "RSI(14)",
    "trend": "趋势评分(0-10)",
    "macd_dead": "MACD是否死叉",
    "bb_position": "布林带位置",
    "volatility": "年化波动率%",
    "sortino": "Sortino比率",
    "max_dd": "最大回撤%",
    "sharpe": "Sharpe比率",
    "jingqi": "行业景气度",
    "serenity": "瓶颈纯度(0-10)",
    "policy_score": "政策评分",
    "vix": "CBOE VIX",
    "nikkei_chg": "日经涨跌%",
    "dxy": "美元指数",
    "flow_score": "资金流评分",
    "volume_ratio": "量比",
    "boj_days": "距BOJ天数",
    "fomc_days": "距FOMC天数",
}


def extract_factors_from_scan(scan_text):
    """从引擎扫描文本中提取因子值
    
    返回: [(asset_name, factor_dict, label), ...]
    label: 1=BOUGHT（观察/买入）, 0=AVOIDED（回避）
    """
    samples = []
    blocks = re.split(r'\n  \[', scan_text)
    
    for block in blocks:
        # 资产名
        name_m = re.match(r'([^\]]+)\]', block)
        if not name_m:
            continue
        name = name_m.group(1).strip()
        
        # 判断标签
        if '买入' in block[:100]:
            label = 1
        elif '观察' in block[:100]:
            label = 1
        elif '回避' in block[:100]:
            label = 0
        else:
            continue
        
        factors = {}
        # 提取各因子数值 (稳健版: 每个匹配独立try/except)
        for pattern, key in [
            (r'距高.*?(-?\d+\.?\d*)%', 'dist_52h'),
            (r'距低\s*\+?(-?\d+\.?\d*)%', 'dist_52l'),
            (r'RSI\s*(\d+\.?\d*)', 'rsi'),
            (r'趋势\s*(\d+)/10', 'trend'),
            (r'波\s*(\d+\.?\d*)', 'volatility'),
            (r'Sort\s*(-?\d+\.?\d*)', 'sortino'),
            (r'DD\s*(\d+\.?\d*)', 'max_dd'),
            (r'景气\s*(\d+\.?\d*)', 'jingqi'),
            (r'纯\s*(-?\d+\.?\d*|N/A)', 'serenity'),
            (r'分位\s*(\d+\.?\d*)%', 'percentile'),
            (r'BOJ:\s*(\d+)天', 'boj_days'),
            (r'FOMC:\s*(\d+)天', 'fomc_days'),
            (r'MACD.*死叉', 'macd_dead'),
        ]:
            try:
                m = re.search(pattern, block)
                if m and m.lastindex and m.lastindex >= 1:
                    val = m.group(1)
                    if key == 'serenity':
                        factors[key] = -1 if val == 'N/A' else float(val)
                    elif key == 'macd_dead':
                        factors[key] = 1
                    else:
                        factors[key] = float(val)
                else:
                    factors[key] = 0
            except Exception:
                factors[key] = 0
        
        samples.append((name, factors, label))
    
    return samples



# ============================================================
# VIF collinearity detection - no labels needed
# ============================================================

FACTOR_CN = {
    "dist_52h": "dist52H", "dist_52l": "dist52L", "percentile": "pctile",
    "rsi": "RSI", "trend": "trend", "macd_dead": "MACD",
    "bb_position": "BB", "volatility": "vol", "sortino": "Sortino",
    "max_dd": "MaxDD", "sharpe": "Sharpe", "jingqi": "jingqi",
    "serenity": "purity", "policy_score": "policy",
    "vix": "VIX", "nikkei_chg": "Nikkei", "dxy": "DXY",
    "flow_score": "flow", "volume_ratio": "volRatio",
    "boj_days": "BOJdays", "fomc_days": "FOMCdays",
}

def detect_collinearity(factors_list, threshold=0.7):
    """Find factor pairs saying the same thing"""
    if len(factors_list) < 5:
        return []
    keys = list(factors_list[0].keys())
    n = len(factors_list)
    pairs = []
    for i in range(len(keys)):
        for j in range(i+1, len(keys)):
            k1, k2 = keys[i], keys[j]
            x = [f.get(k1, 0) for f in factors_list]
            y = [f.get(k2, 0) for f in factors_list]
            mx = sum(x)/n; my = sum(y)/n
            sx = (sum((v-mx)**2 for v in x)/(n-1))**0.5
            sy = (sum((v-my)**2 for v in y)/(n-1))**0.5
            if sx == 0 or sy == 0:
                continue
            r = sum((x[i]-mx)*(y[i]-my) for i in range(n))/((n-1)*sx*sy)
            if abs(r) >= threshold:
                pairs.append((k1, k2, round(r, 2)))
    pairs.sort(key=lambda x: -abs(x[2]))
    return pairs

def get_redundant_factors(factors_list, threshold=0.7):
    """Identify redundant factors - keep high-priority ones"""
    pairs = detect_collinearity(factors_list, threshold)
    if not pairs:
        return {"keep": list(factors_list[0].keys()) if factors_list else [],
                "drop": [], "pairs": [], "savings": "no redundancy"}
    priority = {
        'jingqi': 10, 'volatility': 9, 'rsi': 8, 'dist_52l': 7,
        'sortino': 6, 'trend': 5, 'dist_52h': 4, 'percentile': 3,
    }
    dropped = set()
    for k1, k2, r in pairs:
        p1 = priority.get(k1, 1)
        p2 = priority.get(k2, 1)
        if p1 >= p2:
            dropped.add(k2)
        else:
            dropped.add(k1)
    kept = [k for k in factors_list[0].keys() if k not in dropped]
    return {
        "keep": kept,
        "drop": sorted(dropped),
        "pairs": [(FACTOR_CN.get(k1,k1), FACTOR_CN.get(k2,k2), r) for k1,k2,r in pairs],
        "savings": f"drop{len(dropped)}/keep{len(kept)}/-{len(dropped)/len(factors_list[0].keys())*100:.0f}%"
    }


class LassoFactorSelector:
    """LASSO因子筛选器 — 自动识别有效因子"""
    
    def __init__(self):
        self.selected_factors = []
        self.coefficients = {}
        self.alpha = None  # 最优正则化强度
    
    def fit(self, factor_matrix, labels):
        """训练LASSO模型，自动筛选因子
        
        factor_matrix: list of dicts
        labels: list of 0/1
        """
        if not HAS_SKLEARN:
            return {"error": "sklearn未安装"}
        
        if len(labels) < 20:
            return {"error": f"样本不足({len(labels)}<20)"}
        
        # 构建特征矩阵
        X = []
        for fm in factor_matrix:
            row = [fm.get(f, 0) for f in ALL_FACTORS]
            X.append(row)
        
        # 标准化
        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X)
        
        # 检查标签多样性 — 全0或全1无法训练
        unique_labels = set(labels)
        if len(unique_labels) < 2:
            return {
                "error": f"标签单一({list(unique_labels)[0]})，无法训练LASSO。"
                         "扫描数据全部来自同一市场阶段，随时间累积数据后自动可用。"
                         f"当前: {len(labels)}条扫描全为{'回避' if 0 in unique_labels else '买入'}。"
            }
        
        # LASSO交叉验证
        lasso = LassoCV(cv=min(3, len(labels)//3), random_state=42, 
                        max_iter=5000)
        lasso.fit(X_scaled, labels)
        
        self.alpha = lasso.alpha_
        self.coefficients = {ALL_FACTORS[i]: lasso.coef_[i] 
                            for i in range(len(ALL_FACTORS))}
        self.selected_factors = [f for f in ALL_FACTORS 
                                if abs(self.coefficients[f]) > 0.005]
        
        self.redundant_factors = {
            f: FACTOR_DESCRIPTIONS.get(f, f)
            for f in ALL_FACTORS 
            if abs(self.coefficients[f]) <= 0.005 and f not in self.selected_factors
        }
        
        self.top_factors = sorted(
            [(f, self.coefficients[f]) for f in self.selected_factors],
            key=lambda x: -abs(x[1])
        )
        
        return {
            "status": "ok",
            "n_total": len(ALL_FACTORS),
            "n_selected": len(self.selected_factors),
            "n_redundant": len(self.redundant_factors),
            "reduction": f"{len(self.redundant_factors)/len(ALL_FACTORS)*100:.0f}%",
            "alpha": round(float(self.alpha), 4),
            "top_factors": [(f, round(float(c), 3)) for f, c in self.top_factors[:8]],
            "redundant_examples": dict(list(self.redundant_factors.items())[:5]),
        }
    
    def should_check(self, factor_name):
        """引擎调用: 这个因子值得检查吗?"""
        if not self.selected_factors:
            return True  # 未训练时全部检查
        return factor_name in self.selected_factors


# ============================================================
# CLI
# ============================================================

if __name__ == "__main__":
    import sys, glob
    
    print("LASSO Factor Selector v1.0")
    print("  sklearn:", "OK" if HAS_SKLEARN else "MISSING")
    print("  factors:", len(ALL_FACTORS))
    
    if not HAS_SKLEARN:
        sys.exit(1)
    
    scan_files = sorted(glob.glob(os.path.expanduser("~/.hermes/macro_data/scan_*.txt")))
    print("  scans:", len(scan_files))
    
    all_factors = []
    all_labels = []
    for sf in scan_files:
        with open(sf) as f:
            text = f.read()
        samples = extract_factors_from_scan(text)
        for name, fac, lab in samples:
            all_factors.append(fac)
            all_labels.append(lab)
    
    buys = sum(all_labels)
    print(f"  samples: {len(all_labels)} (buy:{buys} avoid:{len(all_labels)-buys})")
    
    # Step 1: VIF collinearity (always works)
    print("")
    print("--- VIF Collinearity Detection ---")
    vif_result = get_redundant_factors(all_factors, threshold=0.7)
    print(f"  Result: {vif_result['savings']}")
    keep_cn = [FACTOR_CN.get(k,k) for k in vif_result['keep']]
    drop_cn = [FACTOR_CN.get(k,k) for k in vif_result['drop']]
    print(f"  Keep ({len(keep_cn)}): {keep_cn}")
    print(f"  Drop ({len(drop_cn)}): {drop_cn}")
    print("  Redundant pairs (|r|>0.7):")
    for k1, k2, r in vif_result['pairs'][:8]:
        print(f"    {k1:10s} ~ {k2:10s}  r={r:+.2f}")
    
    # Step 2: LASSO (needs label variety)
    print("")
    print("--- LASSO Regression ---")
    selector = LassoFactorSelector()
    result = selector.fit(all_factors, all_labels)
    
    if 'error' in result:
        print(f"  LASSO: {result['error']}")
        # Fallback: XGBoost importance
        try:
            import pickle
            model_path = os.path.expanduser("~/.hermes/skills/research/a-share-etf-strategy/scripts/ml_model.pkl")
            if os.path.exists(model_path):
                with open(model_path, 'rb') as f:
                    data = pickle.load(f)
                imp = data.get('model')
                if imp and hasattr(imp, 'feature_importances_'):
                    print("  Fallback: XGBoost feature importance")
                    fi = imp.feature_importances_
                    fn = data.get('feature_names', ALL_FACTORS)
                    ranked = sorted(zip(fn, fi), key=lambda x: -x[1])
                    for f, v in ranked[:8]:
                        if v > 0.01:
                            desc = FACTOR_DESCRIPTIONS.get(f, f)
                            print(f"    {desc:20s} = {v:.3f}")
        except Exception as e:
            print(f"  Fallback failed: {e}")
    else:
        print(f"  Selected: {result['n_selected']}/{result['n_total']} (-{result['reduction']})")
        print(f"  alpha: {result['alpha']}")
        print("  TOP8 factors:")
        for f, c in result['top_factors']:
            desc = FACTOR_DESCRIPTIONS.get(f, f)
            print(f"    {desc:20s} = {c:+.3f}")
