# 资金流向数据源 v2.0 (2026-08-06更新)

## 北向资金（沪深港通）

### 主数据源：东方财富
```
https://push2.eastmoney.com/api/qt/kamt.kline/get
  ?fields1=f1,f2,f3,f4
  &fields2=f51,f52,f53,f54
  &klt=101&lmt=10

f51=日期 f52=沪股通 f53=深股通 f54=北向合计(元)
```

### 代理模型（API不可用时）
- CNY(40%)+DXY(25%)+VIX(20%)+日经(15%)
- 信号打架 → 置信度中等, 输出"平衡"

## 机构主力资金（行业板块）

### 东方财富fflow API
```
https://push2.eastmoney.com/api/qt/stock/fflow/daykline/get
  ?lmt=1&klt=1&secid=90.{BK代码}
  &fields2=f51,f52,f53,f54,f55,f56,f57

f52=主力 f56=超大单 f55=大单
```

### BK代码映射（关键板块）
| ETF | BK | 说明 |
|------|-----|------|
| 机器人 | BK0890 | |
| 创新药 | BK1041 | |
| 半导体 | BK1036 | 含设备+材料+设计 |
| 人工智能 | BK0800 | |
| 芯片 | BK0900 | |
| 算力 | BK1134 | |

### FAIL阈值（聪明钱否决权）
| 触发 | 后果 |
|------|:--:|
| 北向>100亿流出 | 强行FAIL |
| 行业主力>100亿 | FAIL |
| 连3天流出 | FAIL |
| 超大单>50亿流出 | FAIL |

## ETF资金流（二级市场代理）← v2.0新增

### ⚠️ 一级市场净申购（份额变化）无免费API

测试确认以下数据源全部不可用：
- 东方财富 push2/push2his fflow API → 502 Bad Gateway
- 东方财富 datacenter-web (10+ reportName) → "报表配置不存在"
- 东方财富 fundf10 FundArchivesDatas → 空响应
- 天天基金网 fundgz → 页面404
- 新浪基金/腾讯行情 → 无份额历史数据

### 替代方案：二级市场成交额异动 (`etf_flow_monitor.py`)

**数据源：新浪财经K线API（免费、稳定）**
```
http://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData
  ?symbol=sh518880&scale=240&ma=no&datalen=30

返回: [{day, open, high, low, close, volume}, ...]
```

**核心指标：**
| 指标 | 计算 | 信号 |
|------|------|------|
| 5日量比 | 近5日均成交额 / 前20日均成交额 | >1.5x=放量 |
| 今日量比 | 今日成交额 / 5日均成交额 | >2.5x=单日异动 |
| 连续放量天数 | 成交额>20日均额×1.3的连续天数 | ≥3=趋势性 |
| 板块共振 | 同类ETF(如3只黄金ETF)同时放量 | 确认信号 |

**监测池：** 518880/518800/159934(黄金) + 159516(半导体) + 159770(机器人) + 159992(创新药) + 159840(锂电池) + 561560(电力)

## 期货资金流（持仓量变化）← v2.0新增

### 核心概念

期货没有"主力净流入"概念。**持仓量(open interest)变化 = 资金流入/流出的硬指标：**
| 持仓变化 | 价格方向 | 含义 |
|----------|----------|------|
| 持仓增 | 价涨 | 🔴 多头增仓（资金流入做多） |
| 持仓增 | 价跌 | 🟢 空头增仓（资金流入做空） |
| 持仓减 | — | ⚪ 资金流出（多空平仓） |

### 数据源：akshare（新浪期货日线）

**⚠️ 数据源探索教训（2026-08-06）：**
- 新浪 `hq.sinajs.cn/list=AU0` → 返回2024年旧数据（连续合约bug）
- 东方财富 `futsseapi.eastmoney.com` → 全部404/nodata
- 东方财富 datacenter `RPT_FUTURE_HOLD` → 存在但是基金持仓期货季报，非期货资金流
- **akshare `futures_zh_daily_sina(symbol="AU0")` → ✅ 终极方案**，返回完整日线含`hold`(持仓量)列

**安装：** `pip3 install akshare --break-system-packages`（PEP668限制）

**调用：**
```python
import akshare as ak
df = ak.futures_zh_daily_sina(symbol="AU0")
# 列: date, open, high, low, close, volume, hold, settle
# hold = 持仓量(手)，这是资金流的核心指标
```

### 监测品种（26个）

| 板块 | 品种 |
|------|------|
| 贵金属 | 黄金(AU0)、白银(AG0) |
| 有色 | 沪铜(CU0)、沪铝(AL0)、沪镍(NI0) |
| 黑色 | 螺纹钢(RB0)、铁矿石(I0)、焦炭(J0) |
| 能化 | 原油(SC0)、燃料油(FU0)、PTA(TA0)、甲醇(MA0) |
| 农产品 | 豆粕(M0)、豆油(Y0)、棕榈油(P0)、玉米(C0)、白糖(SR0)、棉花(CF0) |
| 养殖 | 生猪(LH0)、鸡蛋(JD0) |
| 股指 | 沪深300(IF0)、中证500(IC0)、上证50(IH0)、中证1000(IM0) |
| 国债 | 十债(T0)、五债(TF0) |

## 缓存
- `capital_flow_collector.py`每天14:25采集行业主力资金
- 缓存到 `~/.hermes/macro_data/sector_flow_YYYYMMDD.json`
- ETF资金流和期货资金流不缓存（实时拉取，akshare内部有缓存）
- API晚上可能502, 交易时段稳定
