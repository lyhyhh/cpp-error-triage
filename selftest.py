#!/usr/bin/env python3
"""selftest.py — 回归测试

跑法：
    python3 selftest.py

为什么必须有这个文件：
归因规则是启发式的，很容易「修好一个、弄坏两个」。下面这几条断言里，
前三条是防误报的——它们对应的是真实课堂上一定会出现的写法：
变量改名、IDE 格式化加空格、用不同算法但结果正确。
误报比漏报严重得多：漏报老师自己还能看出来，误报一次老师就不信这个工具了。
"""

from __future__ import annotations

import json
import sys

from analyzer import PASS, Task, analyze, diagnose_by_ast

TASK = Task.from_dict(json.load(open("tasks/triangle.json", encoding="utf-8")))
REF = TASK.reference

# 学生把 n 改名成 a，逻辑正确，唯一真错是 endl 放进了内层循环
RENAMED = '''#include <iostream>
using namespace std;
int main(){
    int a;
    cin>>a;
    for(int i=1;i<=a;i++){
        for(int j=1;j<=i;j++){
            cout<<"*"<<endl;
        }
    }
    return 0;
}
'''

# 完全正确，只是 IDE 格式化后条件里带空格
SPACED = '''#include <iostream>
using namespace std;
int main(){
    int n;
    cin>>n;
    for(int i = 1; i <= n; i ++){
        for(int j = 1; j <= i; j ++){
            cout<<"*";
        }
        cout<<endl;
    }
    return 0;
}
'''

cases: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    cases.append((name, ok, detail))


# ---- 1. 防误报：变量改名 ----
tips = diagnose_by_ast(REF, RENAMED)
names = [t[0] for t in tips]
check("变量改名 n→a 不误报循环边界", "循环边界" not in names, str(names))
check("变量改名 n→a 不误报读入变量", "读入变量错" not in names, str(names))
check("变量改名后仍能抓到真错（endl 位置）", "换行位置" in names, str(names))

# ---- 2. 防误报：空格 / 格式化 ----
tips = diagnose_by_ast(REF, SPACED)
check("条件带空格不产生任何误报", tips == [], str([t[0] for t in tips]))

# ---- 3. 防误报：等价解法 ----
for f, label in [("samples/s16_林川.cpp", "while 双层"),
                 ("samples/s17_苏行.cpp", "for 从 0 起"),
                 ("samples/s18_安迪.cpp", "string 拼接")]:
    r = analyze(TASK, f, open(f, encoding="utf-8").read())
    check(f"等价解法判通过：{label}", r.status == PASS, f"{r.status} {r.message[:40]}")

# ---- 4. 该抓的错必须抓到 ----
expectations = [
    ("samples/s02_李梓.cpp", "循环边界"),      # 内层 j<=n，三角形变矩形
    ("samples/s03_王浩.cpp", "换行位置"),      # endl 在内层
    ("samples/s04_张雨.cpp", "语法/符号"),     # 少分号
    ("samples/s05_刘一.cpp", "死循环"),        # i+1 不更新
    ("samples/s07_孙悦.cpp", "循环边界"),      # i<n 少一轮
    ("samples/s11_冯佳.cpp", "缺少换行"),
    ("samples/s13_许洋.cpp", "运行时崩溃"),    # 栈溢出
    ("samples/s14_邓可.cpp", "读入变量错"),    # cin>>i 然后 i 被 for 覆盖
    ("samples/s15_曾曦.cpp", "中文符号"),      # 全角 ＊
]
for f, want in expectations:
    r = analyze(TASK, f, open(f, encoding="utf-8").read())
    hit = want in r.category or want in r.message
    check(f"抓到正确归因：{f.split('_')[1][:6]} → {want}", hit,
          f"category={r.category} msg={r.message[:40]}")

# ---- 4b. 真实数据（/mnt/c/Users/86183/Desktop/题目.txt）----
# 这两条锁住真实课堂打出来的误报，别再犯
import os
if os.path.isdir("real1225"):
    rt = Task.from_dict(json.load(open("tasks/martix.json", encoding="utf-8")))

    r2 = analyze(rt, "2号", open("real1225/martix/02_2号同学_平台0分.cpp", encoding="utf-8").read())
    check("真实/2号 归因是累加未清零", r2.category == "累加未清零", r2.category)
    check("真实/2号 不误报变量未初始化", "未初始化" not in r2.message, r2.message[:50])

    # 1 号是 0 起始遍历可行起点、标准答案 1 起始遍历所有点，两种思路，
    # 工具判不出差异就必须闭嘴，不许瞎报「边界符号不对」
    r1 = analyze(rt, "1号", open("real1225/martix/01_1号同学_平台50分.cpp", encoding="utf-8").read())
    check("真实/1号 不误报循环边界", r1.category != "循环边界", r1.category)
    check("真实/1号 仍能判出结果不对", r1.status != PASS, r1.status)

# s06 内外层都用 i：加了「思路一致性」门槛后，这条归因会主动放弃（变量重合度不够）。
# 宁可漏报也不误报，但状态层面必须还能判出「死循环」。
r6 = analyze(TASK, "samples/s06_赵嘉.cpp", open("samples/s06_赵嘉.cpp", encoding="utf-8").read())
check("死循环样本至少判出超时", r6.category == "死循环", r6.category)

# 积木题两份都是「压根不会做」，工具不许瞎归因
if os.path.isdir("real1225/blocks"):
    bt = Task.from_dict(json.load(open("tasks/blocks.json", encoding="utf-8")))
    for f, who in [("real1225/blocks/03_1号同学_积木_0分.cpp", "积木1号"),
                   ("real1225/blocks/04_2号同学_积木_0分.cpp", "积木2号")]:
        rb = analyze(bt, who, open(f, encoding="utf-8").read())
        check(f"真实/{who} 不瞎归因", rb.category in ("逻辑错误", ""), rb.category)
        check(f"真实/{who} 仍判出结果不对", rb.status != PASS, rb.status)

# 风景点题：1号用 1 起始下标访问声明为 a[n][m] 的数组（越界），
# 2号代码没写完（没有输出）。两份都不能靠瞎猜归因。
if os.path.isdir("real1225/view"):
    st = Task.from_dict(json.load(open("tasks/scenery.json", encoding="utf-8")))
    r = analyze(st, "风景1号", open("real1225/view/01_1号同学_风景点_20分.cpp", encoding="utf-8").read())
    check("真实/风景1号 归因到数组下标", r.category == "数组下标", r.category)
    check("真实/风景1号 提到数组开够大小", "开够" in r.message, r.message[-40:])

    r = analyze(st, "风景2号", open("real1225/view/02_2号同学_风景点_0分.cpp", encoding="utf-8").read())
    check("真实/风景2号 判出无输出", "0 行" in r.message, r.message[:40])

# ---- 5. 导入工具（平台复制的脏数据）----
from import_helper import clean

c, _ = clean("1 | #include <iostream>\n2 | int main(){return 0;}\n")
check("导入：去掉行号前缀", "1 |" not in c and "#include" in c, c[:30])

c, _ = clean("int a；\nfor（int i=0；i<3；i++）{}\n")
check("导入：全角符号转半角", "；" not in c and "（" not in c, c[:40])

c, _ = clean("```cpp\nint main(){}\n```\n")
check("导入：去掉 markdown 围栏", "```" not in c, c[:30])

# ---- 6. 结果稳定 ----
passed = sum(1 for f in ["samples/s01_陈晓.cpp"] if analyze(TASK, f, open(f, encoding="utf-8").read()).status == PASS)
check("满分代码判通过", passed == 1)

# ---- 输出 ----
fails = [c for c in cases if not c[1]]
for name, ok, detail in cases:
    if not ok:
        print(f"  ✗ {name}　{detail}")

print(f"\n{len(cases) - len(fails)}/{len(cases)} 通过", end="")
if fails:
    print("　有失败项")
    sys.exit(1)
print("　全部通过")
