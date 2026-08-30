# Density-SR 支撑/阻力检测工具（2026-08-28集成）

来源: https://github.com/rosemarycox5334-debug/Detect_support_and_resistance_levels （README名 "Density Levels / DENSITY SR"）

## 是什么
本地技术分析库：从OHLCV自动检测支撑/阻力区。V2Fusion算法 = 成交量分布+极值结构+ATR归一化，输出价格区间+score+kind。任意有K线的品种可用（股票/期货/外汇/crypto）。

## 质量评估（GitHub用户名像spam，审计后被打脸——正规量化代码）
- ShiftPlacebo/FixedPlacebo随机对照组——算法真实信息量=与对照组之差，专治"随便画线也像支撑"的自欺
- 130训练/130测试互斥股票池 + walk-forward回测
- 文档自曝短板：触及概率AUC 0.77（强）；守住概率AUC 0.59（弱但校准误差<2pp）——敢写自己短处的工具可信
- 安全审计：无网络回传/无eval-exec/无恶意代码，纯本地Flask+pandas+scipy

## 部署状态
- repo: /tmp/Detect_SR（⚠️ /tmp重启可能被清。恢复：git clone --depth 1 上述URL到/tmp/Detect_SR；更稳做法=clone到~/detect-sr并同步改sr_levels.py的sys.path）
- 依赖scipy/pyarrow/flask已装进~/kronos-venv（与Kronos共享venv）
- 集成脚本: ~/.hermes/scripts/sr_levels.py → sr_levels.json（5只持仓ETF）
- 数据源: 新浪K线CN_MarketData.getKLineData scale=240日线400根（与Kronos同源）
- 未接入18:00盘后cron（用户未确认）。手动跑：~/kronos-venv/bin/python ~/.hermes/scripts/sr_levels.py

## API坑（调试实录，省下次30分钟）
1. sys.path.insert(0, '/tmp/Detect_SR/src') — srlab包在src/下，不是repo根
2. Ctx签名: Ctx(code=, t=, open_=, high=, low=, close=, volume=, atr=, tick=) — open_带下划线；atr必须自己预计算（Wilder平滑，sr_levels.py有现成true_atr()）
3. 用法: V2Fusion().detect(ctx) → list[Level]；再 from srlab.base import annotate; annotate(levels, price, atr) 补dist_pct
4. Level字段: .center/.low/.high/.score/.kind/.confidence/.dist_pct — 没有.price属性（打印用center）
5. confidence需跑其训练好的概率模型才有值，快速集成路径下显示"—"（正常）

## 首跑结果（2026-08-28收盘，留作对照）
| ETF | 现价 | 第一支撑 | 第一阻力 |
|---|---|---|---|
| 518880黄金 | 9.475 | 9.05(-4.5%) | 9.513 / 9.909 |
| 159992创新药 | 0.862 | 0.845(-2%) | 0.918(+6.5%) ← 验证用户手动定的0.92卖点 |
| 159516半导体 | 0.721 | 下方无强支撑 | 0.738(+2.3%) |
| 159770机器人 | 0.990 | 0.989正踩 | 1.054(+6.5%) |
| 512890红利低波 | 1.184 | 1.177/1.163两层 | 上方无近阻力 |

## 使用纪律（与Kronos同层级）
- 支撑/阻力=地图不是信号：坑在哪多深由它说，跳不跳由触发线+事件窗决定
- 定位=交叉验证层：①验证用户人工线位（0.918阻力≈用户0.92卖点✓）②给事件预案标承接带（518880支撑9.05≈XAU4400区≈JH砸坑批1进场带）
- 不单独触发交易，不因"模型说有支撑"而抄底
