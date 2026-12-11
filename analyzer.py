"""analyzer.py — C++ 学生代码错误分级核心

三层判断，全部确定性执行，不含任何模型推理：
  1. 编译层   g++ -fsyntax-only  → 语法 / 符号错误，带行号
  2. 执行层   子进程 + rlimit    → 超时、崩溃、输出不符
  3. 归因层   AST 特征对比        → 逻辑错落在哪个语法结构上
  4. 对齐层   LCS                → 输出从第几个 token 开始不一样

设计原则：诊断结论只能来自真实编译和真实执行结果，
模型（如果有）只允许在最后把结构化结论翻译成人话。
"""

from __future__ import annotations

import os
import re
import resource
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Optional

import tree_sitter_cpp as tscpp
from tree_sitter import Language, Parser

CPP_LANG = Language(tscpp.language())
_PARSER = Parser(CPP_LANG)

# ---------------------------------------------------------------- 状态
PASS = "pass"
COMPILE_ERROR = "compile_error"
TIMEOUT = "timeout"
RUNTIME_ERROR = "runtime_error"
WRONG_OUTPUT = "wrong_output"

STATUS_LABEL = {
    PASS: "通过",
    COMPILE_ERROR: "编译错误",
    TIMEOUT: "死循环/超时",
    RUNTIME_ERROR: "运行崩溃",
    WRONG_OUTPUT: "结果不对",
}

# 错误大类：报告里按这个聚合，避免把 20 个人铺成 20 行
CATEGORY_LABEL = {
    COMPILE_ERROR: "语法/符号",
    TIMEOUT: "死循环",
    RUNTIME_ERROR: "运行时崩溃",
    WRONG_OUTPUT: "逻辑错误",
    PASS: "通过",
}

ERROR_LINE_RE = re.compile(r"^(?P<file>[^:]+):(?P<line>\d+):(?P<col>\d+):\s*(?P<kind>error|warning):\s*(?P<msg>.+)$")


@dataclass
class Case:
    stdin: str
    expected: str


@dataclass
class Task:
    id: str
    title: str
    level: str
    statement: str
    reference: str
    cases: list[Case]

    @classmethod
    def from_dict(cls, d: dict) -> "Task":
        return cls(
            id=d["id"],
            title=d["title"],
            level=d.get("level", ""),
            statement=d.get("statement", ""),
            reference=d["reference"],
            cases=[Case(c["stdin"], c["expected"]) for c in d["cases"]],
        )


@dataclass
class Result:
    student: str
    status: str
    category: str = ""
    message: str = ""            # 一句话诊断，直接给人看
    location: str = ""           # 第几行
    detail: str = ""             # 技术细节（编译器原话、偏差位置）
    failed_case: int = -1        # 第几个用例没过


# ---------------------------------------------------------------- 1. 编译
def compile_cpp(src_path: str, workdir: str, timeout: int = 20) -> tuple[bool, str, str]:
    """返回 (成功, 编译器输出, 可执行文件路径)"""
    exe = os.path.join(workdir, "prog")
    try:
        proc = subprocess.run(
            ["g++", "-std=c++14", "-O0", "-w", "-o", exe, src_path],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, "编译超时（代码可能过大或模板递归过深）", exe
    if proc.returncode != 0:
        return False, proc.stderr, exe
    return True, "", exe


def parse_compile_error(stderr: str) -> tuple[Optional[int], str]:
    """从 g++ 输出里抓第一处 error 的行号和原文"""
    for line in stderr.splitlines():
        m = ERROR_LINE_RE.match(line.strip())
        if m and m.group("kind") == "error":
            return int(m.group("line")), m.group("msg").strip()
    return None, ""


# ---------------------------------------------------------------- 2. 执行
def _apply_limits() -> None:
    """子进程资源上限：防死循环、防爆内存。只在 Linux 生效。"""
    try:
        resource.setrlimit(resource.RLIMIT_CPU, (3, 3))                 # CPU 秒
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))  # 地址空间 256MB
        resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20))   # 写文件 1MB
    except Exception:
        pass


def run_one(exe: str, stdin_data: str, timeout: float = 3.0) -> dict:
    """跑一组用例。返回 status / stdout / stderr

    注意：死循环先撞上的是 RLIMIT_CPU 发出的 SIGXCPU（返回码 -24），
    而不是 Python 的 timeout。两种都要归到「超时」，否则死循环会被
    误报成「崩溃」，给学生的提示就变成一句没用的「程序崩溃」。
    """
    try:
        proc = subprocess.run(
            [exe], input=stdin_data, capture_output=True, text=True,
            timeout=timeout, preexec_fn=_apply_limits, cwd=os.path.dirname(exe),
        )
    except subprocess.TimeoutExpired:
        return {"status": TIMEOUT, "stdout": "", "stderr": "超过 3 秒未结束"}
    if proc.returncode != 0:
        # 24 = SIGXCPU（CPU 时间用尽），9 = SIGKILL，都按超时处理
        if proc.returncode < 0 and -proc.returncode in (9, 24, 11):
            if -proc.returncode == 11:
                return {"status": RUNTIME_ERROR, "stdout": proc.stdout,
                        "stderr": "段错误（SIGSEGV）：多半是数组越界或空指针"}
            return {"status": TIMEOUT, "stdout": proc.stdout, "stderr": "CPU 时间用尽，循环停不下来"}
        return {"status": RUNTIME_ERROR, "stdout": proc.stdout,
                "stderr": proc.stderr or f"进程异常退出，返回码 {proc.returncode}"}
    return {"status": PASS, "stdout": proc.stdout, "stderr": proc.stderr}


# ---------------------------------------------------------------- 3. AST 特征
def _text(src: bytes, node) -> str:
    return src[node.start_byte:node.end_byte].decode("utf-8", "ignore")


def _walk(node):
    """深度优先遍历所有节点"""
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(reversed(n.children))


def endl_depths(code: str) -> list[int]:
    """记录每条输出换行语句所处的循环嵌套深度。

    这是嵌套循环最隐蔽的一个错误：endl 写在内层循环里，
    每打一个星号就换一次行，输出从矩形变成一条竖线。
    只靠看输出很难判断是哪一层的括号放错了，必须看 AST 层级。
    """
    src = code.encode("utf-8")
    tree = _PARSER.parse(src)
    depths: list[int] = []

    def rec(node, depth: int) -> None:
        if node.type in ("for_statement", "while_statement", "do_statement"):
            for ch in node.children:
                rec(ch, depth + 1)
            return
        if node.type == "expression_statement":
            txt = _text(src, node)
            if "endl" in txt or '"\\n"' in txt or "'\\n'" in txt:
                depths.append(depth)
        for ch in node.children:
            rec(ch, depth)

    rec(tree.root_node, 0)
    return depths


def ast_features(code: str) -> dict:
    """提取能反映「思路」的语法特征，不看具体数值，只看结构写法"""
    src = code.encode("utf-8")
    tree = _PARSER.parse(src)
    feats = {
        "for_conds": [],
        "while_conds": [],
        "uninit_decls": [],
        "subscripts": [],
        "int_div": [],
        "loop_vars": set(),
        "output_stmts": [],
        "cin_vars": [],
    }

    for node in _walk(tree.root_node):
        t = node.type

        if t in ("for_statement", "while_statement"):
            cond = node.child_by_field_name("condition")
            if cond is not None:
                c = re.sub(r"\s+", " ", _text(src, cond)).strip()
                key = "for_conds" if t == "for_statement" else "while_conds"
                feats[key].append(c)
            # 收集循环变量名
            if t == "for_statement":
                init = node.child_by_field_name("initializer")
                if init is not None:
                    for m in re.finditer(r"\b([A-Za-z_]\w*)\s*=", _text(src, init)):
                        feats["loop_vars"].add(m.group(1))

        elif t == "declaration":
            # int x;  → 未初始化（没有 init_declarator 子节点）
            has_init = any(ch.type == "init_declarator" for ch in node.children)
            if not has_init:
                txt = re.sub(r"\s+", " ", _text(src, node)).strip()
                # 函数声明、数组声明不算
                if "(" not in txt and txt not in feats["uninit_decls"]:
                    feats["uninit_decls"].append(txt)

        elif t == "subscript_expression":
            idx = node.child_by_field_name("index")
            if idx is not None:
                feats["subscripts"].append(re.sub(r"\s+", " ", _text(src, idx)).strip())

        elif t == "binary_expression":
            op = node.child_by_field_name("operator")
            if op is not None:
                optxt = _text(src, op).strip()
                if optxt == "/":
                    feats["int_div"].append(re.sub(r"\s+", " ", _text(src, node)).strip())
                elif optxt == ">>":
                    left = node.child_by_field_name("left")
                    right = node.child_by_field_name("right")
                    if left is not None and right is not None and "cin" in _text(src, left):
                        feats["cin_vars"].append(_text(src, right).strip())

        elif t == "call_expression":
            txt = re.sub(r"\s+", " ", _text(src, node)).strip()
            if txt.startswith(("cout", "printf", "puts")):
                feats["output_stmts"].append(txt)

    feats["loop_vars"] = sorted(feats["loop_vars"])
    return feats


def _flatten(feats: dict) -> set[str]:
    """把 for/while 条件压成一个集合，便于做差"""
    return set(feats["for_conds"]) | set(feats["while_conds"])


def _boundary_hint(ref_cond: str, kid_cond: str) -> str:
    """把两个条件字符串翻译成一句人话"""
    if "<=" in ref_cond and "<=" not in kid_cond:
        return "边界少了等号"
    if "<" in kid_cond and "<=" in ref_cond:
        return "边界少了等号"
    if ">=" in ref_cond and ">=" not in kid_cond:
        return "边界少了等号"
    if "i++" in ref_cond and "++i" not in kid_cond:
        return "循环变量更新方式不同"
    return "循环条件与参考写法不同"


def line_of(code: str, needle: str) -> int:
    """找某个片段出现在第几行。用于把诊断落到具体行号。"""
    if not needle:
        return 0
    for i, line in enumerate(code.splitlines(), 1):
        if needle in line:
            return i
    return 0


def _has_wide_chars(s: str) -> bool:
    """判断字符串里有没有非 ASCII 字符（中文全角符号、中文引号等）"""
    return any(ord(ch) > 127 for ch in s)


def _cond_sig(cond: str, outer_vars: set[str]) -> tuple:
    """把一个循环条件压成「语义签名」：(运算符, 左操作数角色, 右操作数角色)

    为什么不能直接比条件文本：
      · 学生把 n 改名成 a，文本不同但意思完全一样
      · IDE 格式化会插空格，i<=n 变成 i <= n
    签名只看「用了什么比较符」和「两边分别是什么角色」，跟变量名、空格无关。
    """
    m = re.search(r"<=|>=|==|!=|<|>", cond)
    if not m:
        return ("", "", "")
    op = m.group(0)
    left, right = cond[:m.start()], cond[m.end():]

    def role(operand: str) -> str:
        operand = operand.strip()
        if operand in outer_vars:
            return "OUTER"          # 引用了外层循环变量：内层跟着外层走
        if re.fullmatch(r"-?\d+", operand):
            return "LITERAL"
        return "VAR"                # 普通变量（输入量、已声明的量）

    return (op, role(left), role(right))


def _loop_equiv(a: dict, b: dict) -> bool:
    """判断两个循环的「迭代区间」是否等价。

    0 起始 + `<n` 和 1 起始 + `<=n` 都跑 n 次，是完全等价的写法。
    学生写 0-based、标准答案写 1-based，是极常见的组合，绝不能报错。
    """
    def canon(sp: dict) -> tuple:
        op, l, r = sp["sig"]
        st = sp["start"]
        if st == "1" and op == "<=":
            return ("<", "ZERO", l, r)      # 1 起始 <=  等价于 0 起始 <
        if st == "0" and op == "<":
            return ("<", "ZERO", l, r)
        if st == "0" and op == "<=":
            return ("<=", "ZERO", l, r)
        if st == "?":
            # 起点是变量（x=i），此时 < 和 <= 差一个还是差一个表达式说不准，
            # 只比操作数角色，不比符号，宁可漏报
            return ("~", "?", l, r)
        return (op, st, l, r)

    return canon(a) == canon(b)


def loop_specs(code: str) -> list[dict]:
    """按出现顺序提取每个循环的 (深度, 原始条件, 语义签名, 行号)"""
    src = code.encode("utf-8")
    tree = _PARSER.parse(src)
    specs: list[dict] = []

    def rec(node, outer_vars: set[str], depth: int) -> None:
        if node.type in ("for_statement", "while_statement", "do_statement"):
            cond_node = node.child_by_field_name("condition")
            if cond_node is not None:
                raw = re.sub(r"\s+", "", _text(src, cond_node))
                # while(n>0) 的条件节点会带一层括号，不剥掉会把 "(n" 当成操作数
                while raw.startswith("(") and raw.endswith(")") \
                        and raw.count("(") == raw.count(")") and len(raw) > 2:
                    raw = raw[1:-1]
                init_node = node.child_by_field_name("initializer")
                init_txt = _text(src, init_node) if init_node is not None else ""
                own_vars = set(re.findall(r"\b([A-Za-z_]\w*)\s*=", init_txt))
                sm = re.search(r"=\s*(-?\d+)", init_txt)
                specs.append({
                    "depth": depth,
                    "cond": raw,
                    "sig": _cond_sig(raw, outer_vars),
                    "start": sm.group(1) if sm else "?",
                    "line": node.start_point[0] + 1,
                    "vars": sorted(own_vars),
                })
            # 本层声明的循环变量，作为下一层的外层变量
            my_vars: set[str] = set()
            init = node.child_by_field_name("initializer")
            if init is not None:
                my_vars |= set(re.findall(r"\b([A-Za-z_]\w*)\s*=", _text(src, init)))
            for ch in node.children:
                rec(ch, outer_vars | my_vars, depth + 1)
            return
        for ch in node.children:
            rec(ch, outer_vars, depth)

    rec(tree.root_node, set(), 0)
    return specs


def accum_info(code: str) -> dict[str, dict[str, list[int]]]:
    """找每个变量的「累加位置」和「清零位置」各自的循环深度。

    嵌套循环里最隐蔽也最高频的一类错：sum 声明时赋了 0，但循环里从不清零，
    第二轮开始就在上一轮的结果上继续加。输出会大得离谱，但代码看着完全正常。

    判据：累加发生在循环内（深度 > 0），而清零只发生在循环外（深度 0）→ 错。
    """
    src = code.encode("utf-8")
    tree = _PARSER.parse(src)
    info: dict[str, dict[str, list[int]]] = {}

    def slot(v: str) -> dict[str, list[int]]:
        return info.setdefault(v, {"acc": [], "reset": []})

    def rec(node, depth: int) -> None:
        if node.type in ("for_statement", "while_statement", "do_statement"):
            for ch in node.children:
                rec(ch, depth + 1)
            return

        txt = re.sub(r"\s+", "", _text(src, node))
        if node.type == "assignment_expression":
            if m := re.match(r"^([A-Za-z_]\w*)\+=", txt):
                slot(m.group(1))["acc"].append(depth)
            elif m := re.match(r"^([A-Za-z_]\w*)=\1\+", txt):
                slot(m.group(1))["acc"].append(depth)
            elif m := re.match(r"^([A-Za-z_]\w*)=0$", txt):
                slot(m.group(1))["reset"].append(depth)
        elif node.type == "init_declarator":
            if m := re.match(r"^([A-Za-z_]\w*)=0$", txt):
                slot(m.group(1))["reset"].append(depth)

        for ch in node.children:
            rec(ch, depth)

    rec(tree.root_node, 0)
    return info


def diagnose_by_ast(ref_code: str, kid_code: str) -> list[tuple[str, str, int]]:
    """对比参考代码与学生代码的语法特征，产出 [(错误类别, 人话诊断, 行号)]"""
    ref = ast_features(ref_code)
    kid = ast_features(kid_code)
    tips: list[tuple[str, str, int]] = []

    # ① 循环结构：比「语义签名」
    #    门槛：只有两个程序大部分循环结构一致，才逐点归因。
    #    否则说明是两套完全不同的思路（比如学生压根不会做，随便写了个 n/2），
    #    这时候逐点对比是瞎报，不如老老实实只说「输出不对」。
    ref_specs = loop_specs(ref_code)
    kid_specs = loop_specs(kid_code)
    if ref_specs and kid_specs and len(ref_specs) == len(kid_specs):
        same = sum(1 for a, b in zip(ref_specs, kid_specs) if _loop_equiv(a, b))
        # 两道门槛，缺一不可：
        #  1) 过半循环结构一致 —— 说明是同一套写法
        #  2) 循环变量名重合度 >= 60% —— 说明学生是照这个思路写的
        # 只要有一条不满足，就说明是两套不同的解法（甚至压根不会做），
        # 这时逐位置对比全是噪音，不如闭嘴只说「输出不对」。
        ref_vars = {v for sp in ref_specs for v in sp["vars"]}
        kid_vars = {v for sp in kid_specs for v in sp["vars"]}
        union = ref_vars | kid_vars
        overlap = len(ref_vars & kid_vars) / len(union) if union else 0.0
        if same * 2 >= len(ref_specs) and overlap >= 0.6:
            diffs = [(a, b) for a, b in zip(ref_specs, kid_specs) if not _loop_equiv(a, b)]
            for a, b in diffs[:2]:   # 最多报两处，再多就是噪音
                rop, rl, rr = a["sig"]
                kop, kl, kr = b["sig"]
                lvl = a["depth"] + 1
                if rop != kop:
                    tips.append(("循环边界",
                                 f"第 {lvl} 层循环的边界符号不对：你写的是 ({b['cond']})，"
                                 f"参考是 ({a['cond']})",
                                 b["line"]))
                elif rr != kr:
                    tips.append(("循环边界",
                                 f"第 {lvl} 层循环的上限应该跟着外层变量走："
                                 f"你写的是 ({b['cond']})，参考是 ({a['cond']})",
                                 b["line"]))
                elif rl != kl:
                    tips.append(("循环变量重名",
                                 f"第 {lvl} 层循环用了和外层一样的变量名，会把外层循环搞乱："
                                 f"你写的是 ({b['cond']})，参考是 ({a['cond']})",
                                 b["line"]))

    # ② 变量未初始化：必须是「这个变量自己没初值，又直接被 += 累积」
    #    否则 int a[101][101] 这种「先声明后 cin 赋值」的数组会被误伤
    acc = accum_info(kid_code)
    acc_vars = {v for v, d in acc.items() if d["acc"]}
    ref_uninit = set(ref["uninit_decls"])
    for decl in (d for d in kid["uninit_decls"] if d not in ref_uninit):
        hit = next((v for v in re.findall(r"[A-Za-z_]\w*", decl) if v in acc_vars), None)
        if hit:
            tips.append(("变量未初始化",
                         f"{hit} 声明时没有赋初值就被累加，结果会从内存里的随机值开始",
                         line_of(kid_code, decl)))
            break

    # ③ 数组下标偏移
    if ref["subscripts"] and kid["subscripts"]:
        if set(kid["subscripts"]) - set(ref["subscripts"]) and set(ref["subscripts"]) - set(kid["subscripts"]):
            tips.append((
                "数组下标",
                f"下标写法不同：你用的是 [{', '.join(kid['subscripts'][:3])}]，"
                f"参考写法是 [{', '.join(ref['subscripts'][:3])}]（注意下标从 0 开始）",
                line_of(kid_code, f"[{kid['subscripts'][0]}]"),
            ))

    # ⑤ 换行的位置（嵌套循环里最隐蔽的错）
    ref_depths = endl_depths(ref_code)
    kid_depths = endl_depths(kid_code)
    endl_line = line_of(kid_code, "endl")
    if ref_depths and not kid_depths:
        tips.append(("缺少换行", "代码里完全没有 endl，所有输出会挤在同一行", 0))
    elif ref_depths and kid_depths:
        rm, km = min(ref_depths), min(kid_depths)
        if km > rm:
            tips.append(("换行位置",
                         "endl 写进了内层循环，每输出一个字符就换一次行；"
                         "endl 应该放在内层循环结束之后、外层循环里面", endl_line))
        elif km < rm:
            tips.append(("换行位置",
                         "endl 放到了循环外面，只换一次行；"
                         "应该每打完一行就在外层循环里换一次", endl_line))

    # ⑥ 读进来的变量紧接着被 for 重新赋值，读到的数白读了
    #    判据不能是「跟参考代码的变量名比」——学生把 n 改名成 a 完全正常。
    #    真正的错是：cin>>x，然后 for(x=1; ...)，读到的值被循环初始化覆盖了。
    loop_vars: set[str] = set()
    for sp in kid_specs:
        loop_vars |= set(sp.get("vars", []))
    if kid["cin_vars"] and loop_vars:
        bad = [v for v in kid["cin_vars"] if v in loop_vars]
        if bad:
            tips.append(("读入变量错",
                         f"cin 读进了 {bad[0]}，但 {bad[0]} 紧接着被 for 重新赋值为 1，"
                         f"读进来的数丢了",
                         line_of(kid_code, "cin")))

    # ⑦ 累加变量没在循环里清零（嵌套循环里最高频的隐性错）
    for var, d in acc.items():
        if not d["acc"] or max(d["acc"]) == 0:
            continue
        if d["reset"] and max(d["reset"]) == 0:
            tips.append(("累加未清零",
                         f"{var} 只在循环外赋过一次 0，循环里一直在往上加，"
                         f"第二轮起结果就不对了",
                         line_of(kid_code, f"{var}+=") or line_of(kid_code, var + "=")))
            break
        if not d["reset"]:
            tips.append(("累加未清零",
                         f"{var} 从来没被清零过，所有轮次的结果会串在一起",
                         line_of(kid_code, var + "+=")))
            break

    return tips


# ---------------------------------------------------------------- 编译错人话
COMPILE_HINTS = [
    (r"expected\s+[‘'\"`]?;\s*[’'\"`]?|expected initializer before",
     "上一行末尾可能少了分号 ;"),
    (r"was not declared in this scope", "这个变量名没有定义，多半是拼写错了"),
    (r"expected\s+[‘'\"`]?\}[’'\"`]?\s+at end of input", "大括号没配对，少了 }"),
    (r"expected\s+[‘'\"`]?\)\s*[’'\"`]?", "括号没配对，少了一个 )"),
    (r"no matching function", "函数名或者参数写错了"),
    (r"redefinition of", "同一个变量名定义了两次"),
]


def humanize_compile_error(msg: str) -> str:
    """把 g++ 的原话翻译成孩子看得懂的提示（原话仍然保留在详情里）"""
    for pat, hint in COMPILE_HINTS:
        if re.search(pat, msg):
            m = re.search(r"[‘'\"]([A-Za-z_]\w*)[’'\"]", msg)
            name = m.group(1) if m else ""
            if "not declared" in msg and name:
                return f"变量 {name} 没有定义，检查是不是名字拼错了（比如把 n 写成 {name}）"
            if "redefinition" in msg and name:
                return f"变量 {name} 定义了两次"
            return hint
    return "编译不通过，看详情里的编译器原话"


# ---------------------------------------------------------------- 4. 输出对齐
def _tokenize_output(s: str) -> list[str]:
    """按行和空白切成 token，保留行结构"""
    return [t for t in re.split(r"(\s+)", s.strip()) if t.strip()]


def align_output(expected: str, actual: str) -> dict:
    """按行做最长公共子序列对齐，找输出第一处分叉。

    为什么要 LCS 而不是逐行 diff：
    学生的循环多跑一轮，后面所有行都会错位，逐行对比会从第一行一直报到最后一行；
    LCS 只报真正多出来 / 少了的那一行。
    """
    exp = expected.rstrip("\n").split("\n") if expected.strip() else []
    act = actual.rstrip("\n").split("\n") if actual.strip() else []
    n, m = len(exp), len(act)

    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            dp[i][j] = dp[i + 1][j + 1] + 1 if exp[i] == act[j] else max(dp[i + 1][j], dp[i][j + 1])

    i = j = 0
    while i < n and j < m:
        if exp[i] == act[j]:
            i += 1
            j += 1
            continue
        # 走到这里就是分叉点。行内再找第一处不同的字符。
        el, al = exp[i], act[j]
        k = 0
        while k < min(len(el), len(al)) and el[k] == al[k]:
            k += 1
        return {
            "line": i + 1, "kind": "content",
            "expected": el, "actual": al,
            "char_pos": k + 1,
            "expected_char": el[k] if k < len(el) else "<行结束>",
            "actual_char": al[k] if k < len(al) else "<行结束>",
            "exp_lines": n, "act_lines": m,
        }
    if i < n:
        return {"line": i + 1, "kind": "missing_line", "expected": exp[i],
                "exp_lines": n, "act_lines": m}
    if j < m:
        return {"line": i + 1, "kind": "extra_line", "actual": act[j],
                "exp_lines": n, "act_lines": m}
    return {"line": -1, "kind": "same"}


def describe_alignment(div: dict) -> str:
    """把对齐结果翻译成一句小学生也听得懂的话"""
    if div["line"] < 0:
        return "输出与预期不同"
    line = div["line"]
    if div["kind"] == "missing_line":
        return f"只输出了 {div['act_lines']} 行，少了第 {line} 行（应该是「{div['expected']}」）"
    if div["kind"] == "extra_line":
        return f"输出了 {div['act_lines']} 行，多出第 {line} 行（多出来的内容是「{div['actual']}」）"
    el, al = div["expected"], div["actual"]
    if el[:div["char_pos"] - 1] == al[:div["char_pos"] - 1]:
        if len(al) != len(el):
            return (f"第 {line} 行你输出了 {len(al)} 个字符「{al}」，"
                    f"应该是 {len(el)} 个「{el}」")
        return (f"第 {line} 行第 {div['char_pos']} 个字符不对："
                f"你输出「{div['actual_char']}」，应该是「{div['expected_char']}」")
    return f"第 {line} 行不对：你输出「{al}」，应该是「{el}」"


# ---------------------------------------------------------------- 总调度
def analyze(task: Task, student_name: str, code: str) -> Result:
    """对一份学生代码跑完整流水线"""
    res = Result(student=student_name, status=PASS, category=CATEGORY_LABEL[PASS])

    with tempfile.TemporaryDirectory(prefix="triage_") as tmp:
        src = os.path.join(tmp, "main.cpp")
        with open(src, "w", encoding="utf-8") as f:
            f.write(code)

        ok, cerr, exe = compile_cpp(src, tmp)
        if not ok:
            line, msg = parse_compile_error(cerr)
            res.status = COMPILE_ERROR
            res.category = CATEGORY_LABEL[COMPILE_ERROR]
            res.location = f"第 {line} 行" if line else ""
            res.message = humanize_compile_error(msg) if msg else "编译不通过"
            res.detail = cerr.strip()[:800]
            return res

        for idx, case in enumerate(task.cases):
            out = run_one(exe, case.stdin)
            if out["status"] == TIMEOUT:
                res.status, res.category = TIMEOUT, CATEGORY_LABEL[TIMEOUT]
                res.failed_case = idx
                res.message = f"用例 {idx + 1} 超过 3 秒没结束，循环很可能停不下来"
                tips = diagnose_by_ast(task.reference, code)
                if tips:
                    res.message += "｜" + "；".join(t[1] for t in tips)
                    # 死循环只是表现，归因才是根因（比如内外层变量重名）
                    res.category = tips[0][0]
                    if tips[0][2]:
                        res.location = f"第 {tips[0][2]} 行"
                res.detail = "检查循环变量有没有更新，或者条件永远为真"
                return res
            if out["status"] == RUNTIME_ERROR:
                res.status, res.category = RUNTIME_ERROR, CATEGORY_LABEL[RUNTIME_ERROR]
                res.failed_case = idx
                res.message = out["stderr"].strip().splitlines()[0][:90] if out["stderr"].strip() else "程序崩溃退出"
                res.detail = out["stderr"].strip()[:400] or "返回码非 0"
                return res

            if out["stdout"].strip() != case.expected.strip():
                res.status, res.category = WRONG_OUTPUT, CATEGORY_LABEL[WRONG_OUTPUT]
                res.failed_case = idx
                div = align_output(case.expected, out["stdout"])
                res.message = f"用例 {idx + 1}：" + describe_alignment(div)
                res.detail = (f"预期：{case.expected.strip()[:200]}\n"
                              f"实际：{out['stdout'].strip()[:200]}")
                # 归因：先看输出字符集，再看语法结构
                tips = diagnose_by_ast(task.reference, code)
                if _has_wide_chars(out["stdout"]) and not _has_wide_chars(case.expected):
                    tips.insert(0, ("中文符号",
                                    "输出里有中文全角符号，长得像英文符号但不是同一个字符",
                                    line_of(code, "cout")))
                if tips:
                    res.message += "｜" + "；".join(t[1] for t in tips)
                    res.category = tips[0][0]
                    if tips[0][2]:
                        res.location = f"第 {tips[0][2]} 行"
                return res

    return res
