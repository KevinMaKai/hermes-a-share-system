#!/usr/bin/env python3
"""
执行闭环: 支付宝截图 → OCR → 引擎重校准 v1.0
=============================================
输入: 支付宝ETF详情截图(JPG/PNG)
输出: 自动修正引擎IND参数 + 重跑决策

需要 tesseract-ocr + 中文语言包

校准目标:
  1. 景气度(优于X%行业) → 直接替换引擎IND评分
  2. 主力资金(近20日净流入) → 修正机构评分
  3. 大事筛选(正向/负向事件) → 修正政策/增速评分
  4. 估值水平(优于X%时间) → 修正估值分位
  5. 热度趋势 → 修正周期阶段
"""

import subprocess, json, re, os, sys
from datetime import datetime
from pathlib import Path

# 路径
SKILL_DIR = Path("/home/admin/.hermes/skills/research/a-share-etf-strategy")
IMAGES_DIR = Path("/home/admin/.hermes/cache/images")
CORRECTIONS_LOG = SKILL_DIR / "corrections_log.json"
QUANT_FILE = SKILL_DIR / "scripts" / "quant_decision.py"

def ocr_image(image_path):
    """OCR识别图片文字"""
    tmp = "/tmp/alipay_ocr"
    r = subprocess.run(['tesseract', str(image_path), tmp, '-l', 'chi_sim+eng'],
                       capture_output=True, text=True, timeout=15)
    out_path = tmp + '.txt'
    if os.path.exists(out_path):
        with open(out_path) as f:
            return f.read()
    return ""

def extract_metrics(text):
    """
    从OCR文字中提取支付宝的结构化数据
    """
    result = {}
    
    # 1. 景气度 "优于XX%行业" / "景气度高"
    m = re.search(r'优于\s*(\d+)%\s*(行业|的行业)', text)
    if m:
        rank = int(m.group(1))
        # 优于88%→景气分=88, 映射到0-100
        result['景气排名'] = rank
        result['景气度'] = round(rank * 0.6)  # scale
    
    # 2. 近20日主力资金
    m = re.search(r'近20日.*?([+-]?\d+\.?\d*)\s*亿', text)
    if m:
        flow = float(m.group(1))
        result['近20日资金'] = flow
    
    # 3. 今日主力资金
    m = re.search(r'今日[^日].*?([+-]?\d+\.?\d*)\s*亿', text)
    if m:
        result['今日资金'] = float(m.group(1))
    
    # 4. 估值水平 "优于X%时间" / "较高"/"较低"
    m = re.search(r'估值.*?优于\s*(\d+).*?%', text)
    if m:
        result['估值分位'] = int(m.group(1))
    elif '较高' in text or '高估' in text:
        result['估值水平'] = '偏高'
    elif '较低' in text or '低估' in text:
        result['估值水平'] = '偏低'
    else:
        result['估值水平'] = '合理'
    
    # 5. EFTh关联基金名称
    m = re.search(r'(创新药|半导体|机器人|恒生|红利|科创|稀有金属|云计算|白酒|军工|A50|沪深300|创业板|中证500|人工智能|5G|大数据)', text)
    if m:
        result['资产'] = m.group(1)
    
    # 6. 大事筛选 — 正向/负向事件
    pos_events = re.findall(r'✅[^\n]*', text) or re.findall(r'正向[^\n]*', text)
    if pos_events:
        result['正向事件'] = [e.strip()[:60] for e in pos_events[:3]]
    
    return result


def apply_correction(metrics, target_asset=None):
    """
    将提取的指标应用到引擎参数
    """
    if not metrics:
        return None
    
    asset = target_asset or metrics.get('资产', '')
    if not asset:
        return None
    
    asset_map = {
        '创新药': '创新药', '半导体': '半导体芯片', '机器人': '机器人',
        '恒生': '恒生科技', '红利': '红利低波', '科创': '科创50',
        '稀有金属': '稀有金属', '云计算': '云计算', '白酒': '白酒',
        '军工': '军工', 'A50': 'A50', '沪深300': '沪深300',
        '创业板': '创业板', '中证500': '中证500', '人工智能': '人工智能',
        '5G': '5G通信', '大数据': '大数据',
    }
    
    engine_key = None
    for keyword, key in asset_map.items():
        if keyword in asset:
            engine_key = key
            break
    
    if not engine_key:
        return None
    
    # Build correction patch
    correction = {
        'timestamp': datetime.now().isoformat(),
        'asset': engine_key,
        'original_keyword': asset,
        'corrections': {},
        'source': '支付宝截图OCR',
    }
    
    with open(QUANT_FILE) as f:
        lines = f.readlines()
    
    # Find the IND dict entry for this asset
    # Format: '    "创新药": {"政策":9,"增速":8,...'
    pattern = f'"{engine_key}":'
    target_line = None
    for i, line in enumerate(lines):
        if pattern in line and ('"政策"' in line or '"serenity"' in line):
            target_line = i
            break
    
    if target_line is None:
        return None
    
    # Parse current params
    current_line = lines[target_line]
    params = {}
    for key in ['政策', '增速', '估值', '机构']:
        m = re.search(rf'"{key}":(\d+)', current_line)
        if m:
            params[key] = int(m.group(1))
    
    # Apply corrections
    if '景气度' in metrics:
        new_score = metrics['景气度']
        old_policy = params.get('政策', 5)
        old_growth = params.get('增速', 5)
        # Scale: 景气度X → 政策=(X/100)*10, 增速=(X/100)*10
        new_policy = min(10, max(1, round(new_score / 10)))
        new_growth = min(10, max(1, round(new_score / 12)))
        correction['corrections']['政策'] = {'from': old_policy, 'to': new_policy, 'reason': f"景气度{new_score}(优于{metrics.get('景气排名','?')}%行业)"}
        correction['corrections']['增速'] = {'from': old_growth, 'to': new_growth, 'reason': f'景气度驱动'}
    
    if '近20日资金' in metrics:
        flow_20 = metrics['近20日资金']
        old_inst = params.get('机构', 5)
        if flow_20 > 20:
            new_inst = min(10, old_inst + 2)
        elif flow_20 > 5:
            new_inst = min(10, old_inst + 1)
        elif flow_20 < -20:
            new_inst = max(1, old_inst - 2)
        else:
            new_inst = old_inst
        if new_inst != old_inst:
            correction['corrections']['机构'] = {'from': old_inst, 'to': new_inst, 'reason': f'近20日净流入{flow_20:+.1f}亿'}
    
    if '估值分位' in metrics:
        pct = metrics['估值分位']
        old_val = params.get('估值', 5)
        if pct < 20:
            new_val = 9
        elif pct < 40:
            new_val = 7
        elif pct < 60:
            new_val = 5
        else:
            new_val = 3
        if new_val != old_val:
            correction['corrections']['估值'] = {'from': old_val, 'to': new_val, 'reason': f'估值优于{pct}%时间'}
    
    if '估值水平' in metrics:
        level = metrics['估值水平']
        m = re.search(r'"周期":\s*"([^"]*)"', current_line)
        old_cycle = m.group(1) if m else '未知'
        if level == '偏高' and '景气' in old_cycle:
            new_cycle = '高位回调'
        elif level == '偏低' and '回调' in old_cycle:
            new_cycle = '磨底期→景气拐点'
        else:
            new_cycle = old_cycle
        if new_cycle != old_cycle:
            correction['corrections']['周期'] = {'from': old_cycle, 'to': new_cycle, 'reason': f'估值水平={level}'}
    
    # Apply to file
    if correction['corrections']:
        new_line = lines[target_line]
        for key, change in correction['corrections'].items():
            if key in ['政策', '增速', '估值', '机构']:
                new_line = new_line.replace(f'"{key}":{change["from"]}', f'"{key}":{change["to"]}')
            elif key == '周期':
                new_line = new_line.replace(f'"{change["from"]}"', f'"{change["to"]}"')
        
        lines[target_line] = new_line
        with open(QUANT_FILE, 'w') as f:
            f.writelines(lines)
        
        correction['line_number'] = target_line + 1
        correction['old_line'] = current_line.strip()
        correction['new_line'] = new_line.strip()
        
        # Log it
        log = load_corrections_log()
        log.append(correction)
        save_corrections_log(log)
        
        return correction
    
    return None


def load_corrections_log():
    if CORRECTIONS_LOG.exists():
        with open(CORRECTIONS_LOG) as f:
            return json.load(f)
    return []

def save_corrections_log(log):
    CORRECTIONS_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(CORRECTIONS_LOG, 'w') as f:
        json.dump(log, f, indent=2, ensure_ascii=False)

def process_latest_image():
    """处理最新的截图"""
    if not IMAGES_DIR.exists():
        print("❌ 无图片目录")
        return None
    
    images = sorted(IMAGES_DIR.glob("img_*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not images:
        print("❌ 无截图")
        return None
    
    latest = images[0]
    # Dedup: skip if already processed
    import hashlib
    with open(latest, 'rb') as f:
        img_hash = hashlib.md5(f.read()).hexdigest()
    
    # Check processed list
    processed_file = IMAGES_DIR / ".calibrated"
    if processed_file.exists():
        processed = processed_file.read_text().strip().split('\n') if processed_file.exists() else []
    else:
        processed = []
    
    if img_hash in processed:
        print(f"⏭️ 已处理过: {latest.name}")
        return None
    
    print(f"📷 处理: {latest.name} ({img_hash[:8]})")
    
    text = ocr_image(latest)
    if not text.strip():
        print("❌ OCR无结果")
        return None
    
    print(f"📝 OCR提取 ({len(text)}字符)")
    metrics = extract_metrics(text)
    
    if not metrics:
        print("⚠️ 未识别到行业数据")
        return None
    
    print(f"\n🔍 识别结果:")
    for k, v in metrics.items():
        if isinstance(v, list):
            print(f"  {k}: {v[0][:80]}...")
        else:
            print(f"  {k}: {v}")
    
    result = apply_correction(metrics)
    
    # Mark as processed regardless of result
    processed.append(img_hash)
    processed_file.write_text('\n'.join(processed[-50:]))  # keep last 50
    
    return result


def run():
    print("=" * 60)
    print("  执行闭环: 支付宝截图 → 引擎重校准")
    print(f"  时间: {datetime.now():%Y-%m-%d %H:%M}")
    print("=" * 60)
    
    result = process_latest_image()
    
    if result:
        asset = result['asset']
        corrs = result['corrections']
        print(f"\n{'='*60}")
        print(f"  ✅ 引擎参数已修正: {asset}")
        print(f"  📋 修正 {len(corrs)} 项:")
        for key, change in corrs.items():
            print(f"     {key}: {change['from']}→{change['to']} ({change['reason']})")
        print(f"  📁 日志: {CORRECTIONS_LOG}")
        print(f"\n  ⚡ 请手动重跑: python3 scripts/quant_decision.py {result['original_keyword']}")
    else:
        print("\n  ⚠️ 无修正")
    
    # Show correction history
    log = load_corrections_log()
    if log:
        print(f"\n{'='*60}")
        print(f"  📊 校准历史 ({len(log)}条)")
        for entry in log[-5:]:
            ts = entry['timestamp'][:16]
            print(f"  {ts} {entry['asset']}: {len(entry['corrections'])}项修正")


if __name__ == "__main__":
    run()
