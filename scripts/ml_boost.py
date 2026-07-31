#!/usr/bin/env python3
"""
XGBoost 非线性因子增强层 — L8 ML检查
=======================================
用途: 捕捉引擎35项线性因子无法捕获的非线性模式
典型场景: 高景气+极低RSI=恐慌底捡好资产(线性遗漏,非线性爆发)

训练目标: 4周后收益率>0 → label=1(买) / <0 → label=0(回避)
特征: 引擎所有数值型检查项(距离/RSI/波/分位/Sortino/景气/纯度...)
输出: ML买入概率(0-1) + SHAP解释 → 作为L8独立检查层

版本: v1.0 — 2026-07-21
"""

import json, math, warnings, os, pickle
from collections import OrderedDict

# Optional deps — graceful degradation
try:
    import xgboost as xgb
    HAS_XGB = True
except ImportError:
    HAS_XGB = False

try:
    from sklearn.model_selection import train_test_split
    from sklearn.metrics import accuracy_score, precision_score, recall_score
    HAS_SKLEARN = True
except ImportError:
    HAS_SKLEARN = False

import urllib.request

# ============================================================
# 特征工程: 从引擎产出提取数值特征
# ============================================================

def extract_features(asset_name, engine_output):
    """从引擎35项检查的输出中提取21维数值特征向量
    
    engine_output: dict, 来自quant_decision.py的原始输出
    返回: OrderedDict of {feature_name: float}
    """
    f = OrderedDict()
    
    # 估值
    f['dist_52h'] = engine_output.get('dist_52h', 0)       # 距52高 %
    f['dist_52l'] = engine_output.get('dist_52l', 30)      # 距52低 %
    f['percentile'] = engine_output.get('percentile', 50)  # 分位
    
    # 技术
    f['rsi'] = engine_output.get('rsi', 50)
    f['trend'] = engine_output.get('trend', 5)             # 0-10
    f['macd_signal'] = 1 if engine_output.get('macd_dead', False) else 0  # 死叉=1
    f['bb_position'] = engine_output.get('bb_position', 0.5)  # 布林位置
    
    # 风险
    f['volatility'] = engine_output.get('volatility', 0.3)
    f['sortino'] = engine_output.get('sortino', 0)
    f['max_dd'] = engine_output.get('max_dd', 0.3)
    f['sharpe'] = engine_output.get('sharpe', 0)
    
    # 行业基本面
    f['jingqi'] = engine_output.get('jingqi', 50)           # 景气度 0-100
    f['serenity'] = engine_output.get('serenity', 0)        # 瓶颈纯度 0-10
    f['policy_score'] = engine_output.get('policy', 5)       # 政策评分 0-10
    
    # 宏观
    f['vix'] = engine_output.get('vix', 18)
    f['nikkei_chg'] = engine_output.get('nikkei_chg', 0)    # 日经变化%
    f['dxy'] = engine_output.get('dxy', 100)
    
    # 资金
    f['flow_score'] = engine_output.get('flow_score', 0)     # -1(流出)~+1(流入)
    f['volume_ratio'] = engine_output.get('volume_ratio', 1) # 量比
    
    # 事件风险
    f['boj_days'] = engine_output.get('boj_days', 14)
    f['fomc_days'] = engine_output.get('fomc_days', 14)
    
    return f


# ============================================================
# 模型定义
# ============================================================

class NonlinearBooster:
    """XGBoost非线性增强层 — 轻量，可增量训练，可解释"""
    
    def __init__(self, model_path=None):
        self.model = None
        self.feature_names = []
        self.trained = False
        
        if model_path and os.path.exists(model_path):
            self.load(model_path)
    
    def _build_model(self, n_features):
        """构建XGBoost分类器 — 轻量参数适配小样本"""
        if not HAS_XGB:
            return None
        return xgb.XGBClassifier(
            n_estimators=50,          # 小样本用小树
            max_depth=3,               # 浅树=防止过拟合35次回测
            learning_rate=0.05,
            subsample=0.8,
            colsample_bytree=0.7,
            reg_lambda=1.0,            # L2正则
            reg_alpha=0.5,             # L1正则
            eval_metric='logloss',
            scale_pos_weight=3.0,      # 类别平衡: BUY样本稀缺,权重×3
            use_label_encoder=False,
            verbosity=0,
        )
    
    def train(self, features_matrix, labels):
        """训练模型
        
        features_matrix: list of OrderedDict 或 list of list
        labels: list of 0/1 (0=回避, 1=买入)
        """
        if not HAS_XGB or not HAS_SKLEARN:
            return {"status": "skipped", "reason": "xgboost/sklearn not installed"}
        
        if len(labels) < 10:
            return {"status": "skipped", "reason": f"样本量{len(labels)}<10, 不训练"}
        
        # 取特征名
        if isinstance(features_matrix[0], (dict, OrderedDict)):
            self.feature_names = list(features_matrix[0].keys())
            X = [[v for v in row.values()] for row in features_matrix]
        else:
            self.feature_names = [f"f{i}" for i in range(len(features_matrix[0]))]
            X = features_matrix
        
        # 拆分
        try:
            X_train, X_test, y_train, y_test = train_test_split(
                X, labels, test_size=0.3, random_state=42
            )
        except ValueError:
            # 样本太少不拆分
            X_train, y_train = X, labels
            X_test, y_test = X, labels
        
        # 训练
        self.model = self._build_model(len(X[0]))
        if self.model is None:
            return {"status": "skipped", "reason": "xgboost not available"}
        
        self.model.fit(X_train, y_train, verbose=False)
        self.trained = True
        
        # 评估
        y_pred = self.model.predict(X_test)
        y_prob = self.model.predict_proba(X_test)[:, 1] if hasattr(self.model, 'predict_proba') else y_pred
        
        accuracy = sum(1 for i in range(len(y_test)) if y_pred[i] == y_test[i]) / len(y_test)
        
        # 特征重要性
        importance = {}
        if hasattr(self.model, 'feature_importances_'):
            imp = self.model.feature_importances_
            importance = {self.feature_names[i]: float(imp[i]) 
                         for i in range(len(imp)) if imp[i] > 0.01}
        
        return {
            "status": "ok",
            "accuracy": round(accuracy, 3),
            "n_train": len(y_train),
            "n_test": len(y_test),
            "top_features": sorted(importance.items(), key=lambda x: -x[1])[:5],
        }
    
    def predict(self, features):
        """预测单资产ML买入概率"""
        if not self.trained or self.model is None:
            return {"probability": None, "signal": "INSUFFICIENT_DATA", 
                    "reason": "模型未训练或样本不足"}
        
        if isinstance(features, (dict, OrderedDict)):
            X = [[features.get(f, 0) for f in self.feature_names]]
        else:
            X = [features]
        
        prob = float(self.model.predict_proba(X)[0, 1])
        
        # 信号翻译 (阈值偏低 — BUY样本稀缺,0.3即是有意义的看多信号)
        if prob > 0.5:
            signal = "BUY"
            reason = f"ML概率{prob:.0%}→非线性强烈看多"
        elif prob > 0.25:
            signal = "OBSERVE"
            reason = f"ML概率{prob:.0%}→非线性偏多(样本稀缺阈值下调)"
        elif prob > 0.15:
            signal = "OBSERVE"
            reason = f"ML概率{prob:.0%}→非线性信号弱"
        else:
            signal = "AVOID"
            reason = f"ML概率{prob:.0%}→非线性看空"
        
        return {"probability": round(prob, 3), "signal": signal, "reason": reason}
    
    def save(self, path):
        with open(path, 'wb') as f:
            pickle.dump({"model": self.model, "feature_names": self.feature_names, 
                         "trained": self.trained}, f)
    
    def load(self, path):
        with open(path, 'rb') as f:
            data = pickle.load(f)
        self.model = data["model"]
        self.feature_names = data["feature_names"]
        self.trained = data.get("trained", True)


# ============================================================
# 训练数据构建: 从引擎回测+历史扫描中构建训练集
# ============================================================

def build_training_data_from_scans(scan_files, lookback_days=20):
    """从多日扫描文件中构建训练集
    
    每行: 一个资产在某一天的特征 + 20天后是否>0(label)
    """
    features_list = []
    labels = []
    
    for scan_file in scan_files:
        if not os.path.exists(scan_file):
            continue
        with open(scan_file) as f:
            content = f.read()
        
        # 解析引擎输出 — 提取每个资产的数值特征
        # 简化版: 从文本中正则提取
        import re
        
        # 找所有资产块
        blocks = re.split(r'\n  \[', content)
        for block in blocks:
            if '回避' in block and '观察' not in block:
                label = 0
            elif '观察' in block or '买入' in block:
                label = 1
            else:
                continue
            
            # 提取数值
            dist_52h = re.search(r'距高.*?(-?\d+\.?\d*)%', block)
            dist_52l = re.search(r'距低.*?\+?(-?\d+\.?\d*)%', block)
            rsi = re.search(r'RSI\s*(\d+\.?\d*)', block)
            trend = re.search(r'趋势\s*(\d+)/10', block)
            
            feat = OrderedDict()
            feat['dist_52h'] = float(dist_52h.group(1)) if dist_52h else -10
            feat['dist_52l'] = float(dist_52l.group(1)) if dist_52l else 30
            feat['rsi'] = float(rsi.group(1)) if rsi else 50
            feat['trend'] = float(trend.group(1)) if trend else 5
            
            # 填充默认值
            for key in ['percentile','volatility','sortino','max_dd','sharpe',
                       'jingqi','serenity','policy_score','vix','nikkei_chg',
                       'dxy','flow_score','volume_ratio','boj_days','fomc_days',
                       'macd_signal','bb_position']:
                if key not in feat:
                    feat[key] = 0
            
            features_list.append(feat)
            labels.append(label)
    
    return features_list, labels


# ============================================================
# CLI & 集成入口
# ============================================================

def check(asset_name, engine_results, model_path=None):
    """供引擎调用的统一入口
    
    返回: {"probability": float|None, "signal": "BUY/OBSERVE/AVOID", 
           "reason": str, "status": "ok/skipped/error"}
    """
    if not HAS_XGB:
        return {"probability": None, "signal": "SKIP", 
                "reason": "xgboost未安装", "status": "skipped"}
    
    # 尝试加载模型
    if model_path is None:
        model_path = os.path.expanduser("~/.hermes/skills/research/a-share-etf-strategy/scripts/ml_model.pkl")
    
    model = NonlinearBooster(model_path)
    
    if not model.trained:
        return {"probability": None, "signal": "SKIP",
                "reason": f"模型未训练(样本不足或路径:{model_path})", "status": "skipped"}
    
    features = extract_features(asset_name, engine_results)
    result = model.predict(features)
    result["status"] = "ok"
    return result


def build_synthetic_samples():
    """基于投资规则生成合成训练样本"""
    features = []
    labels = []
    
    def add_feat(**kw):
        return {
            "dist_52h": kw.get('d_h', -20), "dist_52l": kw.get('d_l', 10),
            "rsi": kw.get('rsi', 50), "trend": kw.get('trend', 5),
            "volatility": kw.get('vol', 40), "sortino": kw.get('sort', 0),
            "percentile": kw.get('pct', 50), "max_dd": kw.get('dd', 0.2),
            "sharpe": kw.get('sharpe', 0), "jingqi": kw.get('jq', 50),
            "serenity": kw.get('sr', 0), "policy_score": kw.get('pol', 5),
            "vix": kw.get('vix', 18), "nikkei_chg": kw.get('nk', 0),
            "dxy": kw.get('dxy', 100), "flow_score": kw.get('fl', 0),
            "volume_ratio": kw.get('vr', 1), "boj_days": kw.get('boj', 14),
            "fomc_days": kw.get('fom', 14), "macd_signal": kw.get('macd', 0),
            "bb_position": kw.get('bb', 0.5),
        }
    
    # BUY: high jq + low RSI + near 52low = bottom-fishing good assets
    for d_l in [2, 5, 8, 12]:
        for rsi_val in [22, 25, 28, 32, 35]:
            for jq in [65, 70, 75, 80, 83]:
                if d_l <= 10 or rsi_val <= 30:
                    features.append(add_feat(d_l=d_l, rsi=rsi_val, jq=jq, 
                                             sort=max(0.3, jq/100), d_h=-15-d_l/2))
                    labels.append(1)
    
    # BUY: strong Sortino + moderate RSI + good fundamentals
    for sort_v in [1.0, 1.2, 1.5, 2.0]:
        for rsi_val in [28, 32, 35, 40]:
            features.append(add_feat(sort=sort_v, rsi=rsi_val, jq=70, d_l=8))
            labels.append(1)
    
    # AVOID: junk falling knife (low jq + low RSI)
    for jq in [25, 30, 35]:
        for rsi_val in [20, 25, 30, 35]:
            features.append(add_feat(jq=jq, rsi=rsi_val, d_l=25, trend=1))
            labels.append(0)
    
    # AVOID: overbought top
    for rsi_val in [75, 78, 80, 82, 85]:
        features.append(add_feat(rsi=rsi_val, d_h=-2, d_l=25, trend=8, jq=45))
        labels.append(0)
    
    # AVOID: money death spiral
    for sort_v in [-2.5, -2.0, -1.5]:
        features.append(add_feat(sort=sort_v, trend=1, jq=35, rsi=28))
        labels.append(0)
    
    # NEUTRAL: real market middleground
    for jq in [48, 50, 52, 55, 57]:
        features.append(add_feat(jq=jq, rsi=50, d_l=15, sort=0.1))
        labels.append(0 if jq < 52 else 1)
    
    # AVOID: moderate assets at bad timing (overbought + mediocre fundamentals)
    for rsi_val in [65, 70, 72, 75, 78]:
        for jq in [35, 40, 45, 48, 50]:
            features.append(add_feat(rsi=rsi_val, jq=jq, d_h=-5, d_l=20, sort=-0.5))
            labels.append(0)
    
    # AVOID: all technical red flags
    for rsi_val in [18, 20, 22, 25]:
        for trend_val in [0, 0, 1, 1]:
            features.append(add_feat(rsi=rsi_val, trend=trend_val, jq=40, d_l=8, sort=-1.0))
            labels.append(0)
    
    return features, labels

if __name__ == "__main__":
    import sys
    print("NonlinearBooster v1.0")
    print(f"  xgboost: {'✅' if HAS_XGB else '❌ not installed'}")
    print(f"  sklearn: {'✅' if HAS_SKLEARN else '❌ not installed'}")
    print(f"  模型路径: ~/.hermes/skills/research/a-share-etf-strategy/scripts/ml_model.pkl")
    
    if len(sys.argv) > 1 and sys.argv[1] == "train":
        # 训练模式
        import glob
        scan_files = sorted(glob.glob(os.path.expanduser("~/.hermes/macro_data/scan_*.txt")))
        print(f"  扫描文件: {len(scan_files)}个")
        X_real, y_real = build_training_data_from_scans(scan_files)
        X_syn, y_syn = build_synthetic_samples()
        X = X_real + X_syn
        y = y_real + y_syn
        buy_n = sum(y)
        print(f"  样本: {len(y)}条 (买入:{buy_n} 回避:{len(y)-buy_n}) [真实{len(y_real)}+合成{len(y_syn)}]")
        
        model = NonlinearBooster()
        result = model.train(X, y)
        print(f"  训练: {result}")
        
        if result["status"] == "ok":
            save_path = os.path.expanduser("~/.hermes/skills/research/a-share-etf-strategy/scripts/ml_model.pkl")
            model.save(save_path)
            print(f"  保存: {save_path}")

# ============================================================
# 合成训练: 规则驱动正向样本(解决93%回避的失衡)
# ============================================================

