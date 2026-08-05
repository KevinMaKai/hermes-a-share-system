# 图片→OCR数据提取流程

## 场景

用户发送财经App截图（富途牛牛/同花顺/华尔街见闻等），需要从中提取
行情数据、期货报价、新闻快讯等结构化信息。

## 工具优先级（2026-08-04更新）

| 优先级 | 工具 | 中文准确率 | 速度 | 状态 |
|:--:|------|:--:|:--:|:--:|
| 1️⃣ | **RapidOCR** (ONNX+PaddleOCR模型) | **90%+** | ~11s/图 | ✅ 默认 |
| 2️⃣ | tesseract (chi_sim+eng) | ~60% | ~3s/图 | ✅ fallback |
| 3️⃣ | vision_analyze | 经常幻觉 | — | ❌ 不可靠 |

**关键教训(2026-08-04)**：vision_analyze对华尔街见闻截图产生了完全幻觉——把"利率汇率悖论"的中文内容描述成"AI vs 人类智能信息图表"，编造了完整的内容结构。同一张图RapidOCR准确识别了全部35行中文。**永远不要信任vision_analyze的文字识别能力。**

## RapidOCR（默认 — 2026-08-04部署）

### 调用方式

```bash
# 一键脚本（自动RapidOCR→tesseract回退）
bash ~/.hermes/scripts/ocr.sh <图片路径>

# 直接调用
~/paddle-venv/bin/python3 -c "
from rapidocr import RapidOCR
ocr = RapidOCR()
result = ocr('/path/to/image.jpg')
if result and result.txts:
    for text, score in zip(result.txts, result.scores):
        if score and score > 0.5:
            print(f'[{score:.0%}] {text}')
"
```

### 部署细节

- **venv位置**: `~/paddle-venv/`（隔离环境，不影响系统Python）
- **引擎**: ONNX Runtime（非PaddlePaddle原生引擎）
- **模型**: PP-OCRv6_det_small + PP-OCRv6_rec_small（轻量版，首次自动下载到包内）
- **内存**: ~500MB（vs PaddlePaddle原生>1.7GB→OOM）

### 为什么不用PaddlePaddle原生引擎

1. **OOM (exit 137)**: 1.7GB内存服务器加载完整PaddleOCR模型→被OOM killer杀掉
2. **PIR属性bug**: `NotImplementedError: ConvertPirAttribute2RuntimeAttribute not support [pir::ArrayAttribute<pir::DoubleAttribute>]` — PaddlePaddle 3.3.1后端不兼容
3. **加2G swap也不够**: 即使加了swap，PIR bug仍然crash
4. **结论**: RapidOCR用同样的PaddleOCR模型但跑在ONNX引擎上，更轻更稳

### 安装步骤（如需重建）

```bash
python3 -m venv ~/paddle-venv
~/paddle-venv/bin/pip install --upgrade pip
~/paddle-venv/bin/pip install paddleocr rapidocr onnxruntime
```

## tesseract（fallback）

```bash
# 直接调用
tesseract /path/to/image.jpg - -l chi_sim+eng

# 已安装
# tesseract 4.1.1 + chi_sim语言包
# pytesseract Python接口
```

## 验证流程

```bash
# 确认RapidOCR可用
~/paddle-venv/bin/python3 -c "from rapidocr import RapidOCR; print('OK')"

# 确认tesseract可用
tesseract --list-langs | grep chi_sim
```

## 陷阱

- **vision_analyze 会幻觉**：不是"识别不准"，是完全编造内容。2026-08-04实测把中文新闻截图描述成英文AI信息图表。永远不要用它读截图文字。
- RapidOCR首次运行需下载模型（~100MB，自动完成）
- 大图(1080×2400, 500KB+)需要图片存在 `/home/admin/.hermes/cache/images/` 下
- OCR提取的数值有时会出现分割错误，关键数值建议二次核对
- 英文字符和中文混排时RapidOCR准确率约90-95%
