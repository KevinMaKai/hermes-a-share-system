# Kronos K线预测集成（2026-08-21部署）

清华开源的金融K线基础模型（AAAI 2026，预训练于全球45个交易所120亿条K线）。用户主动提出接入：\"大家都说信息都体现在K线中了，K线的不同周期表达的意思不一样，形态有时候很难判断，通过它可以提升预测准确性\"。

## 部署现状（1.7GB内存机器实测可行）

| 组件 | 位置 | 说明 |
|------|------|------|
| venv | `~/kronos-venv/` | torch-2.13.0+cpu + einops + safetensors，`torch.set_num_threads(1)`防OOM |
| 源码 | `~/kronos-repo/` | git clone github.com/shiyu-coder/Kronos（**pip的`kronos-ml`是同名不同项目**，别装） |
| 模型 | `~/kronos-models/{tokenizer-2k,kronos-mini}/` | mini=4.1M参数16MB，CPU推理单只ETF~5秒(8采样×5日) |
| 预测脚本 | `~/.hermes/scripts/kronos_predict.py` | 5只持仓ETF(518880/159992/159516/159770/512890)，输出`kronos_pred.json` |

## 安装坑（按出现顺序，全踩过）

1. **pip 23.0.1装torch报flit_core错误** → 先`pip install -U pip`再装typing_extensions再装torch（pytorch源的typing_extensions元数据Name用下划线/连字符不一致触发旧pip bug）。
2. **`pip install kronos-ml`装错包** → 那是docker ML工具，不是清华Kronos。必须git clone源码，`from model import Kronos, KronosTokenizer`（repo根目录）。
3. **HF模型下载两跳**：`huggingface_hub`的`hf_hub_download`在墙内LocalEntryNotFoundError → 用`curl -L https://hf-mirror.com/NeoQuasar/<repo>/resolve/main/model.safetensors`直下。⚠️ `/raw/main/`返回的是LFS指针文件(133B)，**必须用`/resolve/main/`**才是真权重。
4. **`from_pretrained()`要求本地目录含config.json**（KronosTokenizer需要16个位置参数→从config.json读），直接指本地目录路径即可，配合`HF_HUB_OFFLINE=1`。
5. **Kronos API要求`pd.Series`不能传`pd.DatetimeIndex`**：`calc_time_stamps()`调`x_timestamp.dt.minute`，Index没有`.dt` → `x_timestamp=pd.Series(pd.to_datetime([...]))`；`y_timestamp`同样要Series（`pd.DataFrame(..., index=y_timestamp)`会KeyError）。predict()返回的是**DataFrame**（列=open/high/low/close/volume/amount），不是数组——取`p['close'].values`。
6. **akshare的东财接口`fund_etf_hist_em`被墙**（RemoteDisconnected）→ 换新浪K线接口：`money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData?symbol=sh518880&scale=240&ma=no&datalen=600`（系统里最稳的源，返回day/open/high/low/close/volume）。amount列Kronos必填，用volume×close近似。

## 运行方式

```bash
export HF_HUB_OFFLINE=1 && ~/kronos-venv/bin/python ~/.hermes/scripts/kronos_predict.py
```
8次采样×T=0.8×top_p=0.85，输出每只ETF的5日均值路径+涨跌投票(up_votes/down_votes)+预测区间。跑全量5只约2-3分钟。

## 🔴 预测结果的定位纪律（对用户的话术已定型）

1. **93% RankIC ≠ 93%胜率**——论文93%是选股排序能力，单标的5日方向预测现实胜率55-60%就算好。
2. **mini模型(4.1M)+zero-shot**：没在A股ETF微调过（1.7GB内存跑不动微调，Kronos-base 102M也不行）。价值=独立的、不看新闻的第二意见，与人工分析+资金流引擎**交叉验证**。
3. **模型信号永远不单独触发交易**：只在\"采样投票≥6/8且与既有计划同向\"时作加强信号。它说+7.8%也不能把弹药全押，它说跌也不能违反30天冷却/四护栏。
4. **跑一个月统计实际命中率后再评估升级**（Kronos-small 24.7M在别处微调）——用数据验证模型，跟用数据验证财经博主一个道理。
5. 首批结果参考值(8/21)：518880 7/8票看跌-1.8%(JH前高位风险)、159516 8/8票看涨+7.8%(与0.730挂单计划同向=加强信号)。**仅记录，未验证胜率前不进决策链。**

## Cron集成（2026-08-21当晚用户确认"要"，已上线）

```
17:40 周一-五  cron 3bbadda3e929 (no_agent, deliver=local, 静默)
              → bash ~/.hermes/scripts/kronos_daily.sh (HF_HUB_OFFLINE=1)
              → 写 kronos_pred.json + 追加 kronos_pred_history.jsonl
18:00 周一-五  盘后报告cron a7354851145a 读 kronos_pred.json
              → 输出「🤖 Kronos预测」栏目
```

**栏目标注规则（已写进a7354851145a prompt）：** 投票≥6/8且与量化+对抗结论同向→标"✅三引擎共振"；分歧→标"⚠️与引擎分歧"；每期固定附"Kronos信号不单独触发交易,仅作交叉验证"。

**历史存档（命中率回测的数据基础）：** `kronos_pred_history.jsonl`每天一行追加不覆盖。~22个交易日后对比pred_close_d5 vs 实际收盘，算方向命中率+幅度误差。**用数据验证模型，跟用数据验证财经博主一个道理。**

## 采样方差实证（8/21当天两次运行的教训）

同一天同数据跑两次：159516两次都是8/8全票(+7.8%→+10.9%，信号稳)；**518880从7/8看跌变成4/4平票**——方向拿不准的标的采样结果会抖。所以看投票比例而非单次结果；投票接近5/3时报"模型自己也拿不准"，不硬给方向。

## 首次实盘记分（诚实记录，2026-08-21启动）

8/21预测518880未来5日看跌(7/8票)→当晚XAU直接+1.3%至4604，正在打脸。**第一次实盘测试正在输——这正是"模型不单独触发交易"规则存在的证明。** 跑完5日窗口记第一个成绩，无论输赢都如实报给用户。

## 里程碑

- 2026-08-21: v0.1部署+首批预测 → 当晚cron集成上线(3bbadda3e929+盘后栏目+历史存档)。下一步：30天后命中率统计。
