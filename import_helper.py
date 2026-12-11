#!/usr/bin/env python3
"""import_helper.py — 把平台上复制下来的代码清理成能编译的 .cpp

51goc 这类平台复制出来的代码长这样：
    1 | #include <iostream>
    2 | using namespace std;
    3 | int main(){

直接存成 .cpp 编译会挂。这个脚本把行号前缀去掉。

用法：
    # 把一个 txt 转成一个 .cpp
    python3 import_helper.py 张三.txt 张三.cpp

    # 批量：目录下所有 .txt 都转成同名 .cpp
    python3 import_helper.py 原始代码/

    # 只预览不写文件
    python3 import_helper.py 张三.txt --dry-run
"""

from __future__ import annotations

import os
import re
import sys

# 常见行号前缀： "1 |"  "1|"  "1."  "1、"  "1\t"  " 1 "
LINE_NO_PATTERNS = [
    re.compile(r"^\s*\d+\s*[|｜]\s?"),          # 1 |  1｜
    re.compile(r"^\s*\d+[.、]\s*"),              # 1.   1、
    re.compile(r"^\s*\d+\s*\t"),                 # 1<TAB>
    re.compile(r"^\s*\d{1,4}\s{2,}(?=\S)"),      # 1    #include（两个以上空格）
]

# 全角符号 → 半角。只处理代码里必然是全角的情况，不碰字符串内容
FULLWIDTH_MAP = str.maketrans({
    "（": "(", "）": ")", "；": ";", "，": ",",
    "｛": "{", "｝": "}", "　": " ",
})


def clean(raw: str) -> tuple[str, dict]:
    """清理一段代码，返回 (干净代码, 统计信息)"""
    stats = {"lines": 0, "line_no_stripped": 0, "fullwidth_fixed": 0}

    # 去掉 markdown 代码围栏
    raw = re.sub(r"^\s*```[a-zA-Z+]*\s*$", "", raw, flags=re.M)

    out_lines = []
    for line in raw.splitlines():
        original = line
        for pat in LINE_NO_PATTERNS:
            new = pat.sub("", line, count=1)
            if new != line:
                line = new
                stats["line_no_stripped"] += 1
                break
        if line != original:
            pass
        out_lines.append(line)
        stats["lines"] += 1

    text = "\n".join(out_lines)

    # 全角括号/分号（在字符串外的概率极高，先粗暴替换，错了人工也能看出来）
    fixed = text.translate(FULLWIDTH_MAP)
    if fixed != text:
        stats["fullwidth_fixed"] = sum(
            1 for a, b in zip(text, fixed) if a != b)

    # 去掉首尾空行
    clean_text = fixed.strip("\n") + "\n"
    return clean_text, stats


def convert_file(src: str, dst: str, dry_run: bool = False) -> bool:
    with open(src, "r", encoding="utf-8", errors="ignore") as f:
        raw = f.read()

    code, stats = clean(raw)

    if not code.strip():
        print(f"  跳过（内容是空的）：{src}")
        return False

    # 简单体检：没有任何 #include 也没有 main，大概率不是 C++ 代码
    if "main" not in code and "#include" not in code:
        print(f"  警告：{src} 里没找到 main 或 #include，确认一下是不是 C++ 代码")

    if dry_run:
        print(f"  --- {src} → {dst}")
        print("\n".join("    " + l for l in code.splitlines()[:12]))
        if code.count("\n") > 12:
            print(f"    ...（共 {code.count(chr(10))} 行）")
    else:
        with open(dst, "w", encoding="utf-8") as f:
            f.write(code)

    notes = []
    if stats["line_no_stripped"]:
        notes.append(f"去掉行号 {stats['line_no_stripped']} 处")
    if stats["fullwidth_fixed"]:
        notes.append(f"全角转半角 {stats['fullwidth_fixed']} 处")
    print(f"  ✓ {os.path.basename(src):28} → {os.path.basename(dst):28} "
          f"{stats['lines']} 行　{'，'.join(notes) if notes else ''}")
    return True


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry_run = "--dry-run" in sys.argv

    if not args:
        print(__doc__)
        return 1

    target = args[0]

    if os.path.isdir(target):
        files = sorted(f for f in os.listdir(target) if f.endswith(".txt"))
        if not files:
            print(f"{target} 里没有 .txt 文件")
            return 1
        print(f"批量转换 {len(files)} 个文件：")
        ok = 0
        for f in files:
            src = os.path.join(target, f)
            dst = os.path.join(target, f[:-4] + ".cpp")
            if convert_file(src, dst, dry_run):
                ok += 1
        print(f"\n完成 {ok}/{len(files)}")
        return 0

    dst = args[1] if len(args) > 1 else os.path.splitext(target)[0] + ".cpp"
    convert_file(target, dst, dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
