#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
kb-doctor.py — 考试知识库一键体检（只读，不改任何文件）

用法：
  python tools/kb-doctor.py                        自动定位并体检（推荐：在新克隆的仓库里直接跑）
  python tools/kb-doctor.py --project CIA-Part3    指定科目
  python tools/kb-doctor.py --kb-root D:\\考试知识库  指定知识库根目录

检查 7 项：
  1. 运行环境 —— Python 版本（≥3.8，纯标准库，零依赖）
  2. 知识库定位 —— 优先级：--kb-root > 环境变量 KB_ROOT > 仓库根目录 > 默认路径
  3. 科目结构 —— _索引.md / 精讲笔记 / 错题库 / 检索协议.md
  4. 工具与词表 —— 6 个工具脚本 + kb-synonyms.txt
  5. 冒烟检索 —— --locate（索引定位）+ 全文检索 各跑一次
  6. 错题库 ID —— kb-id.py --check
  7. 建档完成度 —— _索引.md / 检索协议.md 的模板占位符是否清掉、精讲笔记是否已开工

退出码：0 = 全部通过（可含 ⚠️ 提示）；1 = 有 ❌ 未通过
"""

import argparse
import os
import re
import subprocess
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
DEFAULT_KB = os.path.join(os.path.expanduser("~"), "Documents", "Obsidian Vault", "考试知识库")
MIN_PY = (3, 8)

REQUIRED_SCRIPTS = ["kb-search.py", "kb-id.py", "kb-gaps.py", "kb-links.py", "kb-backfill.py", "kb-fix-glyphs.py"]

CJK_RE = re.compile(r"[\u4e00-\u9fff]{2,8}")
LATIN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{3,}")
# 模板占位符（只对 _索引.md 检；检索协议只检「【实例化」——里的 <名称> 是合法示例）
INDEX_PLACEHOLDERS = ("【填充", "【板块", "<考试名>", "<名称>", "<章节名>", "<知识点名>")
_STOP = {"知识库", "索引", "用途", "说明", "定位", "目录", "the", "and", "for", "with"}


def looks_like_kb(root):
    """根目录下是否有「像科目目录」的子目录：带 _索引.md 或 精讲笔记/。"""
    try:
        names = os.listdir(root)
    except OSError:
        return False
    for n in names:
        if n.startswith("."):
            continue
        p = os.path.join(root, n)
        if os.path.isdir(p) and (os.path.isfile(os.path.join(p, "_索引.md"))
                                 or os.path.isdir(os.path.join(p, "精讲笔记"))):
            return True
    return False


def find_projects(kb_root):
    """列出科目（子目录）：带 _索引.md / 精讲笔记 / 错题库 三者之一。"""
    out = []
    try:
        names = sorted(os.listdir(kb_root))
    except OSError:
        return out
    for n in names:
        if n.startswith("."):
            continue
        p = os.path.join(kb_root, n)
        if not os.path.isdir(p):
            continue
        if (os.path.isfile(os.path.join(p, "_索引.md"))
                or os.path.isdir(os.path.join(p, "精讲笔记"))
                or os.path.isdir(os.path.join(p, "错题库"))):
            out.append(n)
    return out


def resolve_kb_root(cli_value=None):
    """返回 (根目录, 来源说明)。优先级见模块 docstring。"""
    if cli_value:
        return os.path.abspath(cli_value), "--kb-root"
    env = os.environ.get("KB_ROOT")
    if env:
        return os.path.abspath(env), "环境变量 KB_ROOT"
    if looks_like_kb(REPO_ROOT) and os.path.isfile(os.path.join(HERE, "kb-search.py")):
        return REPO_ROOT, "仓库根目录（自动）"
    if os.path.isdir(DEFAULT_KB):
        return DEFAULT_KB, "默认路径"
    return DEFAULT_KB, "未找到"


def run_tool(script, args, kb_root, timeout=90):
    """以 sys.executable 跑同目录工具，返回 (rc, stdout, stderr)。"""
    cmd = [sys.executable, os.path.join(HERE, script)] + list(args)
    env = os.environ.copy()
    env["KB_ROOT"] = kb_root
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return 124, "", "超时"
    except OSError as e:
        return 127, "", str(e)
    return p.returncode, (p.stdout or ""), (p.stderr or "")


def _count_md(folder):
    try:
        return sum(1 for n in os.listdir(folder) if n.endswith(".md") and not n.startswith("_"))
    except OSError:
        return 0


def sample_keywords(kb_root, project):
    """从 _索引.md 标题行抽几个候选关键词做冒烟检索；抽不到再看精讲笔记开头。"""
    cands = []

    def harvest(text, limit, rx=CJK_RE):
        for line in text.splitlines()[:limit]:
            s = line.strip()
            if not s or s.startswith("|"):
                continue
            for m in rx.finditer(s):
                w = m.group(0).strip()
                if len(w) >= 2 and w.lower() not in _STOP and w not in cands:
                    cands.append(w)

    try:
        with open(os.path.join(kb_root, project, "_索引.md"), encoding="utf-8", errors="replace") as f:
            harvest(f.read(), 80)
    except OSError:
        pass
    if not cands:
        jj = os.path.join(kb_root, project, "精讲笔记")
        try:
            for name in sorted(os.listdir(jj)):
                if name.endswith(".md") and not name.startswith("_"):
                    with open(os.path.join(jj, name), encoding="utf-8", errors="replace") as f:
                        harvest(f.read(4000), 60)
                    break
        except OSError:
            pass
    if not cands:               # 全英文科目：退到拉丁词
        try:
            with open(os.path.join(kb_root, project, "_索引.md"), encoding="utf-8", errors="replace") as f:
                harvest(f.read(), 80, LATIN_RE)
        except OSError:
            pass
    return cands[:30]


def _first_line(text, prefix):
    for line in text.splitlines():
        if line.strip().startswith(prefix):
            return line.strip()
    return ""


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kb-doctor", description="考试知识库一键体检（只读，不改任何文件）")
    ap.add_argument("--kb-root", help="知识库根目录（默认：环境变量 KB_ROOT → 仓库根 → 默认路径）")
    ap.add_argument("--project", help="要体检的科目（默认自动选一个）")
    args = ap.parse_args(argv)

    print("=== 考试知识库 · 一键体检 ===")
    print("（只读检查，不会改任何文件）\n")
    fails = 0
    warns = 0

    # ── 1. 运行环境 ─────────────────────────────────────────────
    pyver = ".".join(str(x) for x in sys.version_info[:3])
    if sys.version_info[:2] >= MIN_PY:
        print(f"[1/7] 运行环境   ✅ Python {pyver}（要求 ≥{MIN_PY[0]}.{MIN_PY[1]}，零第三方依赖）")
    else:
        fails += 1
        print(f"[1/7] 运行环境   ❌ Python {pyver} 太旧（要求 ≥{MIN_PY[0]}.{MIN_PY[1]}）—— 升级 Python")

    # ── 2. 知识库定位 ───────────────────────────────────────────
    kb_root, source = resolve_kb_root(args.kb_root)
    if not os.path.isdir(kb_root):
        fails += 1
        print(f"[2/7] 知识库定位 ❌ 找不到目录：{kb_root}（来源：{source}）")
        print("       提示：在仓库根目录运行；或用 --kb-root <知识库根目录> 指定")
        print(f"\n体检结果：❌ {fails} 项未通过")
        return 1
    print(f"[2/7] 知识库定位 ✅ {kb_root}（来源：{source}）")

    # ── 3. 科目结构 ─────────────────────────────────────────────
    projects = find_projects(kb_root)
    if not projects:
        fails += 1
        print("[3/7] 科目结构   ❌ 没找到任何科目目录（应含 _索引.md 或 精讲笔记/）")
        print("       提示：新科目请先按 START-HERE.md 建档；示例科目是 CIA-Part3")
        print(f"\n体检结果：❌ {fails} 项未通过")
        return 1

    if args.project:
        if args.project not in projects:
            fails += 1
            print(f"[3/7] 科目结构   ❌ 指定的科目「{args.project}」不存在；现有：{', '.join(projects)}")
            print(f"\n体检结果：❌ {fails} 项未通过")
            return 1
        target = args.project
    else:
        target = projects[0]

    proj_dir = os.path.join(kb_root, target)
    has_index = os.path.isfile(os.path.join(proj_dir, "_索引.md"))
    has_protocol = os.path.isfile(os.path.join(proj_dir, "检索协议.md"))
    n_jj = _count_md(os.path.join(proj_dir, "精讲笔记"))
    ct_dir = os.path.join(proj_dir, "错题库")
    has_ct = os.path.isfile(os.path.join(ct_dir, "错题记录.md"))

    struct_bad = []
    if not has_index:
        struct_bad.append("缺 _索引.md")
    if struct_bad:
        fails += 1
        print(f"[3/7] 科目结构   ❌ 科目「{target}」：{'；'.join(struct_bad)}")
    else:
        extra = []
        if len(projects) > 1:
            extra.append(f"共 {len(projects)} 个科目：{'、'.join(projects)}")
        if not has_ct:
            warns += 1
            extra.append("还没有错题库（新科目正常）")
        if not has_protocol:
            warns += 1
            extra.append("缺 检索协议.md（可先从 检索协议-模板.md 复制）")
        print(f"[3/7] 科目结构   ✅ 「{target}」· 精讲笔记 {n_jj} 篇 · "
              f"索引 {'✓' if has_index else '✗'} · 错题库 {'✓' if has_ct else '—'} · "
              f"检索协议 {'✓' if has_protocol else '—'}")
        for e in extra:
            print(f"       · {e}")

    # ── 4. 工具与词表 ───────────────────────────────────────────
    missing = [s for s in REQUIRED_SCRIPTS if not os.path.isfile(os.path.join(HERE, s))]
    syn_path = os.path.join(HERE, "kb-synonyms.txt")
    syn_groups = 0
    syn_words = 0
    if os.path.isfile(syn_path):
        try:
            with open(syn_path, encoding="utf-8", errors="replace") as f:
                for raw in f:
                    line = raw.strip()
                    if not line or line.startswith("#"):
                        continue
                    terms = [t.strip() for t in line.split("|") if t.strip()]
                    if len(terms) >= 2:
                        syn_groups += 1
                        syn_words += len(terms)
        except OSError:
            pass

    if missing:
        fails += 1
        print(f"[4/7] 工具与词表 ❌ 缺少脚本：{', '.join(missing)}（应在 {HERE}）")
    else:
        extra_syn = f"同义词表 {syn_groups} 组 / {syn_words} 词" if syn_groups else "同义词表（空或缺失，检索仍可用）"
        if not syn_groups:
            warns += 1
        print(f"[4/7] 工具与词表 ✅ {len(REQUIRED_SCRIPTS)}/{len(REQUIRED_SCRIPTS)} 工具齐全 · {extra_syn}")

    # ── 5. 冒烟检索 ─────────────────────────────────────────────
    if missing:
        print("[5/7] 冒烟检索   ⏭ 跳过（工具不全）")
    else:
        rc_info, out_info, err_info = run_tool("kb-search.py", ["--info"], kb_root)
        ok_info = (rc_info == 0 and "可搜索" in out_info)
        if not ok_info:
            fails += 1
            print(f"[5/7] 冒烟检索   ❌ kb-search --info 失败：{(err_info or out_info).strip()[:160]}")
        else:
            kw = None
            n_locate = 0
            for cand in sample_keywords(kb_root, target):
                rc_l, out_l, _ = run_tool("kb-search.py", ["--locate", cand, "--project", target], kb_root)
                if rc_l == 0 and "命中" in out_l:
                    kw = cand
                    m = re.search(r"命中文件：(\d+)", out_l)
                    n_locate = int(m.group(1)) if m else 0
                    break
            if not kw:
                fails += 1
                print(f"[5/7] 冒烟检索   ❌ --locate 试了多个关键词都没命中（索引可能为空或损坏）")
            else:
                rc_s, out_s, err_s = run_tool("kb-search.py", [kw, "--project", target, "--max-files", "1"], kb_root)
                if rc_s != 0 or "命中" not in out_s:
                    fails += 1
                    print(f"[5/7] 冒烟检索   ❌ 全文检索「{kw}」没命中：{(err_s or out_s).strip()[:160]}")
                else:
                    m2 = re.search(r"命中「.*?」：(\d+) 处", out_s)
                    n_hit = m2.group(1) if m2 else "?"
                    print(f"[5/7] 冒烟检索   ✅ locate「{kw}」→ {n_locate} 个文件 · 全文检索 → {n_hit} 处")

    # ── 6. 错题库 ID ────────────────────────────────────────────
    if missing or not has_ct:
        if not has_ct and not missing:
            print("[6/7] 错题库 ID   ⏭ 跳过（该科目还没有错题记录）")
        else:
            print("[6/7] 错题库 ID   ⏭ 跳过")
    else:
        rc_i, out_i, err_i = run_tool("kb-id.py", ["--check", "--project", target], kb_root)
        line_i = _first_line(out_i, "错题 ")
        if rc_i == 0:
            print(f"[6/7] 错题库 ID   ✅ {line_i or '全部合规'}")
        elif "没有错题记录" in (err_i + out_i):
            warns += 1
            print("[6/7] 错题库 ID   ⚠️ 没有错题记录（新科目正常）")
        else:
            fails += 1
            print(f"[6/7] 错题库 ID   ❌ {line_i or '校验未通过'} —— 详见：python tools/kb-id.py --check --project {target}")

    # ── 7. 建档完成度 ────────────────────────────────────────────
    build_issues = []
    if has_index:
        try:
            with open(os.path.join(proj_dir, "_索引.md"), encoding="utf-8", errors="replace") as f:
                idx_text = f.read()
            n_ph = sum(idx_text.count(m) for m in INDEX_PLACEHOLDERS)
            if n_ph:
                build_issues.append(f"_索引.md 还有 {n_ph} 处模板占位符（【填充】/【板块…】/<考试名> 等）")
        except OSError:
            pass
    if has_protocol:
        try:
            with open(os.path.join(proj_dir, "检索协议.md"), encoding="utf-8", errors="replace") as f:
                n_inst = f.read().count("【实例化")
            if n_inst:
                build_issues.append(f"检索协议.md 还有 {n_inst} 处【实例化】未填")
        except OSError:
            pass
    if n_jj == 0:
        build_issues.append("精讲笔记为空（还没写考点精讲）")
    if build_issues:
        warns += 1
        print("[7/7] 建档完成度 ⚠️ 尚未建完：")
        for it in build_issues:
            print(f"       · {it}")
        print("       → 按 START-HERE.md 把建档走完（索引 / 协议 / 精讲），再跑本命令")
    else:
        print(f"[7/7] 建档完成度 ✅ _索引.md 无占位符 · 检索协议已实例化 · 精讲笔记 {n_jj} 篇")

    # ── 汇总 ────────────────────────────────────────────────────
    print("\n" + "─" * 60)
    if fails:
        print(f"体检结果：❌ {fails} 项未通过" + (f"（另有 {warns} 条提示）" if warns else ""))
        print("按上面每项的提示处理后，再跑一次本命令。")
        return 1
    if warns:
        print(f"体检结果：✅ 基础通过（有 {warns} 条提示）")
        if build_issues:
            print("⚠️ 知识库尚未建完 —— 按 START-HERE.md 完成建档后再开刷。")
    else:
        print("体检结果：✅ 全部通过")
    print("\n下一步（把 <科目> 换成你的科目名）：")
    print(f"  python tools/kb-search.py --locate \"考点关键词\" --project {target}")
    print(f"  python tools/kb-search.py \"关键词\" --project {target}")
    print(f"  python tools/kb-gaps.py --project {target}      # 覆盖率体检")
    print(f"  python tools/kb-links.py --project {target}     # 死链体检")
    print("若想检查自己的知识库： python tools/kb-doctor.py --kb-root \"<知识库根目录>\" --project <科目>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
