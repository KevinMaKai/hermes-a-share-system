# 真实宏观经济数据前置采集架构

> Session: 2026-08-05 | Commits: `a2d762b`(初版) → `cdc363d`(FRED全自动) → `afd103d`(JSON解析鲁棒性)
> 起因: 用户批评"你从哪看到的全球增长上行？你作为AI工程化落地，必须有可靠的实时的前置信息获取"

## 问题诊断

旧引擎 `EconomicCycle.determine()` 用三个**市场代理指标**判断增长方向：

| 代理指标 | 代码逻辑 | 问题 |
|---------|---------|------|
| 收益率曲线利差 | 10Y-2Y >0.5 → growth_up +2 | 这是**市场预期**，不是真实GDP增长 |
| 纳指5日趋势 | 涨>1% → growth_up +1 | 这是**市场情绪**，不是经济数据 |
| 铜金比 | >0.00018 → growth_up +1 | 这是**商品市场**，不是GDP/PMI |

DeepSeek对抗审查（ICL首轮）直接打D级：全球增长上行没有真实GDP/PMI数据支撑。

## 解决方案：real_macro_fetcher.py + FRED API（全自动）

### 数据源优先级（高→低）

```
1. FRED API (FRED_API_KEY已配置在 ~/.hermes/.env)
   → 美联储官方数据，全自动拉取12项系列
   → CPI同比从指数自动计算 (obs[0]/obs[12]-1)
   → 12小时缓存
   → 系列ID: GDP/A191RL1Q225SBEA/CPIAUCSL/UNRATE/FEDFUNDS/T10YIE/DGS10/DGS2/T10Y2Y/PCEPILFE

2. Yahoo Finance API (稳定可靠)
   → 实时市场数据: ^TNX(10Y)/TIP/^IRX(2Y)/DX-Y.NYB(GC=F/^VIX

3. 手动覆盖文件 (~/.hermes/macro_data/real_macro_override.json)
   → 已不再需要(FRED全自动)，保留作为备用注入机制

4. 搜索引擎 (Bing/DuckDuckGo HTML)
   → 最后fallback，反爬严重
```

### FRED API 技术细节

**API调用格式：**
```
https://api.stlouisfed.org/fred/series/observations?series_id={ID}&api_key={KEY}&file_type=json&limit=15&sort_order=desc
```

**CPI同比自动计算：** FRED返回的CPIAUCSL是指数值(如332.568)，不是百分比。需要拉13条数据(limit=15)，用第1条(最新)除以第13条(去年同月)减1：
```python
cpi_yoy = (obs[0].value / obs[12].value - 1) * 100  # → 3.5%
```

**关键系列ID：**
| FRED ID | 含义 | 备注 |
|---------|------|------|
| A191RL1Q225SBEA | GDP增长率(年化) | 直接返回百分比 |
| CPIAUCSL | CPI指数 | 需手动算同比 |
| UNRATE | 失业率 | 直接返回百分比 |
| FEDFUNDS | 联邦基金利率 | 直接返回百分比 |
| T10YIE | 10年盈亏平衡通胀率 | 市场通胀预期 |
| DGS10 / DGS2 | 10Y/2Y名义收益率 | 日频 |

### 当前真实数据快照（2026-08-05, FRED自动拉取）

| 指标 | 值 | 来源 |
|------|-----|------|
| GDP增长率(Q2) | 1.5% | FRED A191RL1Q225SBEA |
| CPI同比 | 3.5% | FRED CPIAUCSL(算同比) |
| 失业率 | 4.2% | FRED UNRATE |
| 联邦基金利率 | 3.63% | FRED FEDFUNDS |
| 10Y盈亏平衡通胀 | 2.23% | FRED T10YIE |
| 美10Y收益率 | 4.70% | FRED DGS10 |
| 美2Y收益率 | 4.25% | FRED DGS2 |
| 黄金 | $4,193 | Yahoo GC=F |
| DXY | 99.8 | Yahoo DX-Y.NYB |
| VIX | 16.5 | Yahoo ^VIX |

### 周期判断对比

```
旧引擎(代理指标):
  利差>0.5 → growth_up +2
  纳指涨 → growth_up +1  
  铜金比高 → growth_up +1
  → 判"增长上行"，但只是市场指标在猜

新引擎(FRED真实数据):
  GDP 1.5% (温和增长) → +1
  失业率 4.2% → 中性
  → 判"增长上行"(GDP>0即增长，温和)
  通胀: CPI 3.5% (≥3.0%) → +2
  → 判"通胀上行"
  → 周期: 过热期 (增长↑ + 通胀↑)
```

### 关键教训

1. **FRED API是终极方案** — 用户提供API key后，12项官方数据全自动拉取，不再需要手动注入或搜索引擎。一次配好永久自动。
2. **CPI需要算同比** — FRED返回的是指数值不是百分比，需要拉13条数据(limit=15)用今年/去年同月计算。
3. **代理指标不是不能用，但不能作为唯一依据** — 利差/铜金比可以作为辅助交叉验证，但主判断必须基于GDP/PMI/CPI等真实数据。
4. **Yahoo Finance是实时市场数据的稳定来源** — 利率/黄金/DXY/VIX通过Yahoo API可靠获取。
5. **搜索引擎抓取不稳定** — TradingEconomics/DuckDuckGo/Bing的HTML抓取反爬严重，不应作为主数据源。

### ICL教训链

本轮ICL审查（DeepSeek审查GLM）累积15条教训，覆盖9个类别：
数据校验/信号逻辑/权重计算/逻辑一致性/技术指标/可操作性/宏观协调/分析框架/数据完整性/风险控制
