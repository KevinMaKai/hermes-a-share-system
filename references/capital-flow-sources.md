# 资金流向数据源

## 北向资金（沪深港通）

**主源**：东方财富沪深港通日频K线API
```
https://push2.eastmoney.com/api/qt/kamt.kline/get
  ?fields1=f1,f2,f3,f4&fields2=f51,f52,f53,f54&klt=101&lmt=10
```
- 免费，无需Key
- f52=沪股通, f53=深股通, f54=合计(元)
- 交易日14:25可获取当日数据
- 晚上/周末可能502，此时用代理模型

**备用代理**：
```
北向方向 = CNY(40%) + DXY(25%) + VIX(20%) + 日经(15%)
→ CNY升值+DXY弱+VIX低 = 流入（高置信）
→ CNY贬值+DXY强+VIX高 = 流出（高置信）
```

## 行业主力资金（板块资金流向）

**主源**：东方财富板块资金流向API
```
https://push2.eastmoney.com/api/qt/stock/fflow/daykline/get
  ?lmt=1&klt=1&fields1=f1,f2,f3,f7
  &fields2=f51,f52,f53,f54,f55,f56,f57
  &secid=90.{bkcode}
```
- f52=主力净流入, f53=小单, f54=中单, f55=大单, f56=超大单
- BK代码对照表见 `capital_flow.py` 中的 `SECTOR_BK_MAP`
- 交易日14:25批量采集→缓存到 `~/.hermes/macro_data/sector_flow_YYYYMMDD.json`
- 非交易时间可能502 → 引擎读缓存兜底

## 全市场主力

```
&secid=1.000001  → 上证指数级别主力资金
```
- 主力净流出>500亿 → 系统性减仓预警

## 机构资金代理（量价配合）

ETF成交量趋势判断机构行为：
- 放量涨=资金涌入(机构加仓)
- 放量跌=恐慌出逃(机构减仓)  
- 缩量跌=无人接盘(等)
- 缩量涨=空头衰竭(可试探)

## 权重股异动

前10大重仓股实时涨跌检测（Yahoo Finance）：
- 单股日涨>7%=涨停预警
- 重仓股(>8%)日涨>5%=追高预警
- 5日累涨>15%=过热预警
- 异动覆盖>25%权重=FAIL