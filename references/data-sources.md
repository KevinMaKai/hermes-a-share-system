# 数据源 & 实时行情抓取

## A股ETF实时行情（首选腾讯qt.gtimg.cn）

**腾讯接口最实时，秒级更新，比新浪可靠。**

```bash
# 单只ETF
curl -s "http://qt.gtimg.cn/q=sh562500" -H "User-Agent: Mozilla/5.0"

# 批量
for code in sh562500 sz159516 sh562800 sh516510 sh515880 sz159995; do
  curl -s "http://qt.gtimg.cn/q=$code" -H "User-Agent: Mozilla/5.0"
done
```

返回格式：`v_sh562500="1~名称~代码~现价~昨收~开盘~成交量~..."`

关键字段：现价(第4)、昨收(第5)、开盘(第6)、最高、最低

## 美股 & 宏观（Yahoo Finance）

```bash
curl -sL "https://query2.finance.yahoo.com/v8/finance/chart/NVDA?range=2d&interval=1d" \
  -H "User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
```

JSON中 `chart.result[0].meta` 包含：
- `regularMarketPrice` — 最新价
- `previousClose` — 昨收
- `fiftyTwoWeekHigh` / `fiftyTwoWeekLow` — 52周高低

## 常用标的代码

### 美股
| 标的 | Yahoo代码 |
|------|-----------|
| NASDAQ | ^IXIC |
| NVDA | NVDA |
| Neocloud | NBIS, CRWV, IREN, CIFR, WULF |
| 恐慌指数 | ^VIX |
| 美债10Y | ^TNX |
| 美元指数 | DX-Y.NYB |
| 黄金 | GC=F |
| 原油 | CL=F |
| 人民币 | USDCNY=X |

### A股指数
| 指数 | Yahoo代码 |
|------|-----------|
| 上证 | 000001.SS |
| 创业板 | 399006.SZ |
| 科创50 | 000688.SS |
| 沪深300 | 000300.SS |

### A股ETF
| ETF | 腾讯代码 |
|-----|----------|
| 机器人 | sh562500 (天弘) / sz159770 (易方达) |
| 半导体设备 | sz159516 |
| 稀有金属 | sh562800 |
| 云计算 | sh516510 |
| 芯片 | sz159995 |
| 通信 | sh515880 / sh515050 |

## 场外联接基金净值（新浪接口）

```bash
curl -s "http://hq.sinajs.cn/list=fu_018344" -H "Referer: https://finance.sina.com.cn"
```

返回：名称,时间,净值,累计净值,累计净值,0,涨跌幅,日期,估算值,估算涨跌幅
（GBK编码，需 `iconv -f GBK -t UTF-8`）

## ⚠️ 已知问题

- Yahoo Finance的A股指数数据有延迟（通常是前一日收盘价）
- 腾讯ETF数据实时，但A股指数用Yahoo时需标注"截至前收盘"
- 新浪基金净值一天只更新一次（15:00后）
- 美股Yahoo数据盘中是实时，盘后是收盘价
