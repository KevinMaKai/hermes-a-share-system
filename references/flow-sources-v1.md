# 资金流向数据源 v1.0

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

## 缓存
- `capital_flow_collector.py`每天14:25采集
- 缓存到 `~/.hermes/macro_data/sector_flow_YYYYMMDD.json`
- API晚上可能502, 交易时段稳定
