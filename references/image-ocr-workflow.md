# 图片→OCR数据提取流程

## 场景

用户发送财经App截图（富途牛牛/同花顺/华尔街见闻等），需要从中提取
行情数据、期货报价、新闻快讯等结构化信息。

## 工具链

```bash
# Step 1: 定位图片文件
ls -la /home/admin/.hermes/cache/images/img_*.jpg

# Step 2: 检查文件有效性
python3 -c "from PIL import Image; img=Image.open('path'); print(img.size, img.mode)"

# Step 3: OCR提取中文
tesseract /path/to/image.jpg /tmp/ocr_output -l chi_sim+eng

# Step 4: 查看结果
cat /tmp/ocr_output.txt
```

## 已安装依赖

| 组件 | 安装命令 | 用途 |
|------|----------|------|
| tesseract 4.1.1 | `sudo yum install -y tesseract` (epel) | OCR引擎 |
| chi_sim语言包 | `sudo wget -O /usr/share/tesseract/tessdata/chi_sim.traineddata https://github.com/tesseract-ocr/tessdata/raw/main/chi_sim.traineddata` | 中文识别 |
| PIL/Pillow | `pip3 install pillow` | 图片尺寸检查 |
| pytesseract | `pip3 install pytesseract` | Python OCR接口 |

## 验证流程

```bash
# 确认环境
tesseract --list-langs | grep chi_sim
python3 -c "import pytesseract; print('OK')"
```

## 输出格式

OCR输出包含三部分：
1. **图片元数据**：分辨率估算（如 364 DPI）、文件尺寸
2. **结构化行情**：数值行（如 `15101 ¢ 最高 15264 & 开 15227`）
3. **中文文本**：新闻快讯、公司公告等

## 陷阱

- vision_analyze 对直接上传的图片格式兼容性差 → 优先用 tesseract OCR
- 大图(1080×2400, 500KB+)需要图片存在 `/home/admin/.hermes/cache/images/` 下
- Chi_sim语言包不是yum源里有的，需要从GitHub下载
- OCR提取的数值有时会出现分割错误（如 `-0.001 / 1.109` 被识别为两个数字）
- 英文字符和中文混排时准确率约85-90%，关键数值建议二次核对
