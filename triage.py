#!/usr/bin/env python3
"""triage.py — C++ 学生代码错误分级与定位工具

用法：
    python3 triage.py --task tasks/triangle.json --students samples/
    python3 triage.py --task tasks/triangle.json --students samples/ --out out/report.html

定位：只解决「编译能过、但结果不对」这类逻辑错误。
语法/符号错不归本工具管 —— IDE 的实时提示比任何工具都准，学生自己就能改。

输出一张单文件 HTML 报告，断网可开、可直接投屏。
"""

from __future__ import annotations

import argparse
import glob
import html as html_lib
import json
import os
import sys
from collections import Counter
from datetime import datetime

from analyzer import (CATEGORY_LABEL, COMPILE_ERROR, PASS, RUNTIME_ERROR,
                      STATUS_LABEL, TIMEOUT, WRONG_OUTPUT, Task, analyze)

STATUS_COLOR = {
    PASS: "#2e7d32",
    WRONG_OUTPUT: "#ef6c00",
    COMPILE_ERROR: "#8a929c",
    TIMEOUT: "#c62828",
    RUNTIME_ERROR: "#c62828",
}

TEACHING_ADVICE = {
    "循环边界": "下次课先用 2 分钟讲 for 的 < 和 <=：走一遍 i=1..n 时 < 少一轮、<= 刚好，"
             "让学生自己数。这是本班最高频的错，值得占掉一个例题。",
    "循环缺失": "学生少写的往往是最后一层循环。建议下次课让他们先把循环骨架画出来再写代码。",
    "变量未初始化": "累加变量必须先置 0。可以在黑板上写 int sum; 然后指着内存图问「这里面现在是多少」。",
    "数组下标": "统一强调下标从 0 开始、范围是 0..n-1。用一排格子编号演示，不要只讲规则。",
    "整数除法": "两个 int 相除会截断。让学生亲手跑 3/2，看到 1 而不是 1.5，比讲十遍有用。",
    "换行位置": "endl 放错层是嵌套循环最典型的错。先让他们画括号层级，再决定 endl 写在第几层里面。",
    "缺少换行": "所有输出挤一行，说明 endl 整个漏了。可以让他们对着期望输出数一数有几行。",
    "读入变量错": "cin 读进了错的变量，后面的循环就在用未初始化的值。建议写代码时先圈出「谁是输入」。",
    "死循环": "死循环多半是循环变量没更新。让学生手动模拟三轮，写出每轮 i 的值。",
    "运行时崩溃": "多与数组越界或除零有关。用边界用例（n=1、n=0）带他们跑一遍。",
    "逻辑错误": "结果不对但归因没命中，属于个别思路问题，适合课后单独看。",
}


def load_students(path: str) -> list[tuple[str, str]]:
    """读学生代码。支持目录（多个 .cpp）或单个文件。"""
    if os.path.isfile(path):
        files = [path]
    else:
        files = sorted(glob.glob(os.path.join(path, "*.cpp")) +
                       glob.glob(os.path.join(path, "*.cc")))
    out = []
    for f in files:
        with open(f, "r", encoding="utf-8", errors="ignore") as fh:
            out.append((os.path.basename(f), fh.read()))
    return out


def draw_bar(counts: Counter, total: int) -> str:
    """纯 CSS 条形图，不依赖任何 JS 库，断网也能看"""
    if not counts:
        return '<div class="empty">这一批没有逻辑错误。</div>'
    rows = []
    for name, cnt in counts.most_common():
        pct = cnt / total * 100 if total else 0
        color = STATUS_COLOR.get(name)
        if color is None:
            color = "#c62828" if name in ("死循环", "运行时崩溃") else "#ef6c00"
        rows.append(f"""
      <div class="bar-row">
        <div class="bar-label">{name}</div>
        <div class="bar-track"><div class="bar-fill" style="width:{max(pct, 4):.1f}%;background:{color}"></div></div>
        <div class="bar-num">{cnt} 人 · {pct:.0f}%</div>
      </div>""")
    return "\n".join(rows)


def render(task: Task, results: list, out_path: str) -> None:
    total = len(results)

    # 口径：编译错不参与主统计
    compiled = [r for r in results if r.status != COMPILE_ERROR]
    no_compile = [r for r in results if r.status == COMPILE_ERROR]
    passed = [r for r in compiled if r.status == PASS]
    wrong = [r for r in compiled if r.status != PASS]

    counts = Counter(r.category for r in wrong)

    advice_items = []
    for name, cnt in counts.most_common(3):
        tip = TEACHING_ADVICE.get(name)
        if tip:
            advice_items.append(f"<li><b>{name}（{cnt} 人）</b>：{tip}</li>")
    if not advice_items:
        advice_items.append("<li>这一批没有集中的逻辑错误，可以按原计划推进。</li>")
    if no_compile:
        advice_items.append(
            f"<li><b>未通过编译（{len(no_compile)} 人）</b>：分号、括号、变量名拼写这类问题，"
            f"让学生自己在 IDE 里看波浪线解决，比老师逐个改效率高得多。</li>")

    rows = []
    for r in sorted(wrong, key=lambda x: (x.category, x.student)):
        color = STATUS_COLOR.get(r.status, "#555")
        rows.append(f"""
      <tr>
        <td class="mono">{r.student}</td>
        <td><span class="tag" style="background:{color}">{STATUS_LABEL[r.status]}</span></td>
        <td class="cat">{html_lib.escape(r.category)}</td>
        <td class="loc">{html_lib.escape(r.location or "—")}</td>
        <td class="diag">{html_lib.escape(r.message)}</td>
      </tr>""")

    fail_rows = "".join(
        f'<li><span class="mono">{r.student}</span>　{r.location}　{r.message}</li>'
        for r in sorted(no_compile, key=lambda x: x.student))

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{task.title} · 班级错误诊断</title>
<style>
  :root {{ --ink:#1a1a1a; --blue:#1a3a6b; --line:#e3e6ea; --bg:#f7f8fa; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; padding:32px 40px 60px; background:var(--bg); color:var(--ink);
         font-family:"Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif;
         font-size:15px; line-height:1.65; }}
  h1 {{ font-size:26px; color:var(--blue); margin:0 0 6px; letter-spacing:.5px; }}
  .sub {{ color:#5b6470; font-size:13px; margin-bottom:26px; }}
  .card {{ background:#fff; border:1px solid var(--line); border-radius:10px;
           padding:22px 26px; margin-bottom:20px; }}
  .card h2 {{ font-size:17px; color:var(--blue); margin:0 0 16px;
              padding-left:10px; border-left:4px solid var(--blue); }}
  .kpis {{ display:flex; gap:16px; margin-bottom:20px; flex-wrap:wrap; }}
  .kpi {{ flex:1; min-width:132px; background:#fff; border:1px solid var(--line);
          border-radius:10px; padding:16px 18px; }}
  .kpi .n {{ font-size:30px; font-weight:700; line-height:1.1; }}
  .kpi .t {{ font-size:12px; color:#5b6470; margin-top:4px; }}
  .bar-row {{ display:flex; align-items:center; gap:12px; margin-bottom:10px; }}
  .bar-label {{ width:96px; font-size:13px; color:#3a4450; text-align:right; }}
  .bar-track {{ flex:1; height:18px; background:#eef0f3; border-radius:9px; overflow:hidden; }}
  .bar-fill {{ height:100%; border-radius:9px; }}
  .bar-num {{ width:96px; font-size:12px; color:#5b6470; }}
  table {{ width:100%; border-collapse:collapse; font-size:13.5px; }}
  th {{ text-align:left; padding:10px; background:#eef2f7; color:var(--blue);
        font-weight:600; border-bottom:2px solid #d6dde6; }}
  td {{ padding:10px; border-bottom:1px solid var(--line); vertical-align:top; }}
  tr:hover td {{ background:#fafbfd; }}
  .mono {{ font-family:Consolas,"Courier New",monospace; font-size:12.5px; color:#3a4450; }}
  .cat {{ white-space:nowrap; color:#b25000; font-weight:600; }}
  .loc {{ white-space:nowrap; color:#c62828; font-size:12.5px; }}
  .tag {{ display:inline-block; padding:2px 10px; border-radius:11px; color:#fff;
          font-size:12px; white-space:nowrap; }}
  ul {{ margin:0; padding-left:22px; }}
  li {{ margin-bottom:8px; }}
  .muted {{ color:#8a929c; font-size:12.5px; }}
  .empty {{ color:#5b6470; }}
  footer {{ margin-top:26px; color:#8a929c; font-size:12px; text-align:center; }}
  @media print {{ body {{ background:#fff; padding:0; }} .card {{ break-inside:avoid; }} }}
</style>
</head>
<body>
  <h1>{task.title} · 班级错误诊断</h1>
  <div class="sub">{html_lib.escape(task.level)} ｜ 题面：{html_lib.escape(task.statement)} ｜ 生成于 {datetime.now().strftime("%Y-%m-%d %H:%M")}</div>

  <div class="kpis">
    <div class="kpi"><div class="n" style="color:{STATUS_COLOR[PASS]}">{len(passed)}</div><div class="t">结果正确 / {total} 份</div></div>
    <div class="kpi"><div class="n" style="color:#ef6c00">{len(wrong)}</div><div class="t">逻辑错误（编译能过）</div></div>
    <div class="kpi"><div class="n" style="color:#5b6470">{len(compiled)}</div><div class="t">通过编译 / {total} 份</div></div>
    <div class="kpi"><div class="n" style="color:#8a929c">{len(no_compile)}</div><div class="t">未通过编译（IDE 自查）</div></div>
  </div>

  <div class="card">
    <h2>逻辑错误归因（只统计编译通过的 {len(compiled)} 份）</h2>
    {draw_bar(counts, len(compiled))}
  </div>

  <div class="card">
    <h2>逐人诊断</h2>
    <table>
      <thead><tr><th style="width:130px">学生代码</th><th style="width:100px">状态</th>
      <th style="width:100px">归因</th><th style="width:80px">位置</th><th>诊断</th></tr></thead>
      <tbody>{''.join(rows) if rows else '<tr><td colspan="5" class="empty">编译通过的都做对了。</td></tr>'}
      </tbody>
    </table>
  </div>

  {'<div class="card"><h2>未通过编译 <span class="muted">（建议学生用 IDE 自查）</span></h2><ul>' + fail_rows + '</ul></div>' if no_compile else ''}

  <div class="card">
    <h2>下次课怎么补</h2>
    <ul>{''.join(advice_items)}
    </ul>
  </div>

  <footer>由 triage.py 生成 · 诊断全部来自真实编译与真实执行，不含模型推测</footer>
</body>
</html>"""

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)


def main() -> int:
    ap = argparse.ArgumentParser(description="C++ 学生代码错误分级与定位")
    ap.add_argument("--task", required=True, help="题目 JSON 路径")
    ap.add_argument("--students", required=True, help="学生代码目录或单个 .cpp")
    ap.add_argument("--out", default="out/report.html", help="报告输出路径")
    args = ap.parse_args()

    with open(args.task, "r", encoding="utf-8") as f:
        task = Task.from_dict(json.load(f))

    students = load_students(args.students)
    if not students:
        print(f"没找到 .cpp 文件：{args.students}")
        return 1

    print(f"题目：{task.title}（{len(task.cases)} 个用例）")
    print(f"学生代码：{len(students)} 份\n")

    results = []
    for name, code in students:
        r = analyze(task, name, code)
        results.append(r)
        flag = "✓" if r.status == PASS else "✗"
        print(f"  {flag} {name:26} {STATUS_LABEL[r.status]:8} {r.message[:78]}")

    render(task, results, args.out)
    ok = sum(1 for r in results if r.status == PASS)
    print(f"\n结果正确 {ok}/{len(results)}　报告：{os.path.abspath(args.out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
