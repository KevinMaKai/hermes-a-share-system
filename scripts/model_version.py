#!/usr/bin/env python3
"""
模型版本管理 v1.0
=================
快照 → 变更记录 → 回滚

依赖: 已存在 git repo (scripts/ 目录下初始化)
"""

import subprocess, json, hashlib, os
from datetime import datetime
from pathlib import Path

SKILL_DIR = Path("/home/admin/.hermes/skills/research/a-share-etf-strategy")
VERSIONS_FILE = SKILL_DIR / "model_versions.json"
SCRIPTS_DIR = SKILL_DIR / "scripts"
REFERENCES_DIR = SKILL_DIR / "references"

TRACKED_FILES = [
    "scripts/quant_decision.py",
    "scripts/data_fetcher.py",
    "scripts/sentiment_analyzer.py",
    "scripts/kline_analyzer.py",
    "scripts/capital_flow.py",
    "scripts/deterministic_validator.py",
    "scripts/news_aggregator.py",
    "references/investment-logic-chain.md",
    "references/serenity-framework.md",
    "references/investment-classics.md",
    "SKILL.md",
]

def get_file_hash(filepath):
    """SHA256 of a file"""
    full = SKILL_DIR / filepath if not filepath.startswith('/') else Path(filepath)
    if not full.exists():
        return None
    with open(full, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()[:12]


def snapshot(label="", auto=False):
    """拍摄当前引擎快照"""
    snap = {
        'version': len(load_versions()) + 1,
        'timestamp': datetime.now().isoformat(),
        'label': label or ('自动快照' if auto else f'快照 {datetime.now():%m-%d %H:%M}'),
        'auto': auto,
        'files': {},
        'params': {},
    }
    
    # Hash tracked files
    for f in TRACKED_FILES:
        h = get_file_hash(f)
        if h:
            snap['files'][f] = h
    
    # Extract key params from quant_decision.py
    quant = SKILL_DIR / "scripts" / "quant_decision.py"
    if quant.exists():
        with open(quant) as f:
            content = f.read()
        
        # Extract IND dict
        import re
        ind_matches = re.findall(r'"([^"]+)":\s*\{[^}]+\}', content)
        for name in ind_matches:
            m = re.search(rf'"{name}":\s*\{{([^}}]+)\}}', content)
            if m:
                snap['params'][name] = m.group(1).strip()
    
    # Save
    versions = load_versions()
    versions.append(snap)
    with open(VERSIONS_FILE, 'w') as f:
        json.dump(versions, f, indent=2, ensure_ascii=False)
    
    return snap


def load_versions():
    if VERSIONS_FILE.exists():
        with open(VERSIONS_FILE) as f:
            return json.load(f)
    return []


def diff_versions(v1_idx, v2_idx):
    """比较两个版本的差异"""
    versions = load_versions()
    if v1_idx >= len(versions) or v2_idx >= len(versions):
        return None
    
    v1 = versions[v1_idx]; v2 = versions[v2_idx]
    diff = {'added': [], 'removed': [], 'changed': [], 'params_changed': {}}
    
    # File changes
    all_files = set(v1['files'].keys()) | set(v2['files'].keys())
    for f in sorted(all_files):
        h1 = v1['files'].get(f)
        h2 = v2['files'].get(f)
        if h1 is None and h2:
            diff['added'].append(f)
        elif h2 is None and h1:
            diff['removed'].append(f)
        elif h1 != h2:
            diff['changed'].append(f)
    
    # Param changes
    all_params = set(v1.get('params',{}).keys()) | set(v2.get('params',{}).keys())
    for p in sorted(all_params):
        p1 = v1.get('params',{}).get(p)
        p2 = v2.get('params',{}).get(p)
        if p1 != p2:
            diff['params_changed'][p] = {'from': p1, 'to': p2}
    
    return diff


def rollback(version_idx=None, dry_run=False):
    """
    回滚到指定版本
    用git checkout恢复tracked files的版本
    """
    versions = load_versions()
    if not versions:
        print("❌ 无版本可供回滚")
        return False
    
    if version_idx is None:
        version_idx = len(versions) - 2  # 回滚到上一个
    
    if version_idx < 0 or version_idx >= len(versions):
        print(f"❌ 版本索引 {version_idx} 超出范围 (0-{len(versions)-1})")
        return False
    
    target = versions[version_idx]
    current = versions[-1]
    
    print(f"\n{'='*60}")
    print(f"  回滚: v{current['version']} → v{target['version']}")
    print(f"  目标: {target['label']} ({target['timestamp'][:16]})")
    print(f"{'='*60}")
    
    diff = diff_versions(version_idx, len(versions)-1)
    if diff:
        if diff['params_changed']:
            print("\n  📊 参数将回滚:")
            for p, change in diff['params_changed'].items():
                print(f"     {p}: {change['to'][:60]} → {change['from'][:60]}")
        if diff['changed']:
            print(f"\n  📁 {len(diff['changed'])} 个文件将回滚:")
            for f in diff['changed']:
                print(f"     {f}")
    
    if dry_run:
        print("\n  🧪 演练模式 — 未实际执行")
        return True
    
    # Actual rollback using git
    os.chdir(SKILL_DIR)
    
    # Try git restore
    for f in TRACKED_FILES:
        full = SKILL_DIR / f
        if full.exists() and f in diff.get('changed',[]) + diff.get('added',[]):
            try:
                subprocess.run(['git', 'checkout', f'HEAD~{current["version"]-version_idx}', '--', f],
                             cwd=SKILL_DIR, capture_output=True, timeout=5)
            except:
                pass
    
    # Create a new version marking the rollback
    snapshot(label=f"回滚到 v{target['version']}: {target['label']}", auto=True)
    
    print(f"\n  ✅ 已回滚到 v{target['version']}并创建新快照")
    return True


def changelog(n=10):
    """显示最近N个版本的变更"""
    versions = load_versions()
    if not versions:
        print("📭 无版本记录")
        return
    
    print(f"\n{'='*60}")
    print(f"  📜 版本变更记录 (共 {len(versions)} 版)")
    print(f"{'='*60}")
    
    for i, v in enumerate(versions[-n:]):
        icon = "🔄" if v.get('auto') else "📸"
        print(f"\n  v{v['version']:03d} {icon} {v['label']}")
        print(f"       {v['timestamp'][:16]}")
        
        if i > 0:
            diff = diff_versions(i-1+len(versions)-min(n,len(versions)), i+len(versions)-min(n,len(versions)))
            if diff and diff.get('params_changed'):
                for p, change in diff['params_changed'].items():
                    print(f"       {p}: {change['from'][:40]} → {change['to'][:40]}")


def run():
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'snapshot'
    
    if cmd == 'snapshot':
        label = sys.argv[2] if len(sys.argv) > 2 else ''
        snap = snapshot(label=label)
        print(f"✅ v{snap['version']:03d} {snap['label']}")
        print(f"   {len(snap['files'])} files tracked, {len(snap.get('params',{}))} params")
    
    elif cmd == 'log':
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 10
        changelog(n)
    
    elif cmd == 'diff':
        v1 = int(sys.argv[2]) if len(sys.argv) > 2 else len(load_versions())-2
        v2 = int(sys.argv[3]) if len(sys.argv) > 3 else len(load_versions())-1
        diff = diff_versions(v1, v2)
        if diff:
            print(f"\nv{v1} → v{v2}:")
            for f in diff['changed']:
                print(f"  📝 {f}")
            for p, c in diff.get('params_changed',{}).items():
                print(f"  📊 {p}: {c['from'][:40]} → {c['to'][:40]}")
    
    elif cmd == 'rollback':
        idx = int(sys.argv[2]) if len(sys.argv) > 2 else None
        dry = '--dry' in sys.argv
        rollback(idx, dry_run=dry)
    
    elif cmd == 'init':
        snapshot(label="初始化基线 v1.0", auto=False)
        print("✅ 基线快照已创建")
    
    else:
        print("用法: python3 model_version.py [snapshot|log|diff|rollback|init]")


if __name__ == "__main__":
    run()
