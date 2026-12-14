#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_kb_doctor.py — kb-doctor.py 回归测试

跑法：python "C:\\...\\exam-knowledge-base\\tools\\test_kb_doctor.py"

覆盖：
  - 干净夹具 → 全绿退出 0
  - 路径不存在 / 科目不存在 / 缺 _索引.md → 退出 1 且有中文提示
  - KB_ROOT 环境变量、--kb-root 优先级
  - 冒烟关键词优先中文（不会把 "Part" 这种英文当第一个候选）
  - 真实仓库根自动识别（不设 KB_ROOT 也能找到 CIA-Part3）
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("kb-doctor.py")


def _load():
    spec = importlib.util.spec_from_file_location("kb_doctor", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


doctor = _load()


def build_fixture(root):
    """最小可体检知识库：_索引.md + 精讲笔记（可直接被 kb-id 扫描）+ 错题记录（合法 ID）。"""
    proj = Path(root) / "projA"
    (proj / "精讲笔记").mkdir(parents=True)
    (proj / "错题库").mkdir(parents=True)
    (proj / "检索协议.md").write_text("# 检索协议（projA）\n", encoding="utf-8")
    (proj / "_索引.md").write_text(
        "# projA 索引\n\n## 治理与风险管理\n\n- 第一节\n", encoding="utf-8")
    (proj / "精讲笔记" / "D1-示例.md").write_text(
        "# A 治理\n\n## 考点 1.1a 测试考点\n\n正文内容。\n", encoding="utf-8")
    (proj / "错题库" / "错题记录.md").write_text(
        "## 错题 2026-01-01-001 — 测试题\n\n"
        "- **题目**：示例题干\n"
        "- **正确答案：A**\n"
        "- **知识点ID**：D1-A-1.1a 测试考点\n"
        "- **复盘**：示例复盘\n",
        encoding="utf-8")
    return proj


def run_doctor(*args, env_kb=None):
    env = os.environ.copy()
    env.pop("KB_ROOT", None)
    if env_kb is not None:
        env["KB_ROOT"] = env_kb
    env["PYTHONIOENCODING"] = "utf-8"
    p = subprocess.run([sys.executable, str(SCRIPT), *args],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


class DoctorTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        build_fixture(self.root)

    def tearDown(self):
        self._tmp.cleanup()

    def test_clean_fixture_passes(self):
        rc, out = run_doctor("--kb-root", self.root)
        self.assertEqual(rc, 0, out)
        self.assertIn("体检结果：✅", out)
        self.assertIn("工具与词表", out)
        self.assertIn("同义词表", out)
        self.assertIn("[7/7] 建档完成度 ✅", out)

    def test_missing_root_fails_with_hint(self):
        rc, out = run_doctor("--kb-root", os.path.join(self.root, "nope-dir"))
        self.assertEqual(rc, 1)
        self.assertIn("找不到目录", out)
        self.assertIn("体检结果：❌", out)

    def test_unknown_project_fails(self):
        rc, out = run_doctor("--kb-root", self.root, "--project", "NOPE")
        self.assertEqual(rc, 1)
        self.assertIn("不存在", out)

    def test_missing_index_reported(self):
        # 只有精讲笔记、没有 _索引.md 的科目 → 应被识别为科目但结构不通过
        p = Path(self.root) / "projB"
        (p / "精讲笔记").mkdir(parents=True)
        (p / "精讲笔记" / "D1-示例.md").write_text("## 考点 1.1a 测试\n", encoding="utf-8")
        rc, out = run_doctor("--kb-root", self.root, "--project", "projB")
        self.assertEqual(rc, 1)
        self.assertIn("缺 _索引.md", out)

    def _make_scaffold(self, name):
        """模拟刚按模板复制出来、还没填的空骨架（占位符都在 + 精讲为空）。"""
        p = Path(self.root) / name
        (p / "精讲笔记").mkdir(parents=True)
        (p / "_索引.md").write_text(
            "# <考试名> — 知识库索引（骨架模板）\n\n-- 【填充：按你的考试补充具体说明】\n"
            "| 【板块一】 | | | |\n", encoding="utf-8")
        (p / "检索协议.md").write_text(
            "# 检索协议模板\n\n按【实例化】说明替换【实例化】内容。\n", encoding="utf-8")
        return p

    def test_scaffold_placeholders_flagged_not_failed(self):
        """只有模板占位符的空骨架：rc=0（可运行）但第 7 项要亮 ⚠️ 并列出 3 件事。"""
        self._make_scaffold("projS")
        rc, out = run_doctor("--kb-root", self.root, "--project", "projS")
        self.assertEqual(rc, 0, out)
        self.assertIn("[7/7] 建档完成度 ⚠️ 尚未建完", out)
        self.assertIn("占位符", out)
        self.assertIn("【实例化】未填", out)
        self.assertIn("精讲笔记为空", out)
        self.assertIn("知识库尚未建完", out)

    def test_clean_fixture_has_no_build_warning(self):
        rc, out = run_doctor("--kb-root", self.root)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("尚未建完", out)
        self.assertNotIn("⚠️", out)

    def test_env_kb_root_is_used(self):
        rc, out = run_doctor(env_kb=self.root)   # 不传 --kb-root，走环境变量
        self.assertEqual(rc, 0, out)
        self.assertIn("环境变量 KB_ROOT", out)

    def test_cli_kb_root_beats_env(self):
        rc, out = run_doctor("--kb-root", self.root, env_kb=os.path.join(self.root, "does-not-exist"))
        self.assertEqual(rc, 0, out)
        self.assertIn("来源：--kb-root", out)

    def test_sample_keyword_prefers_cjk(self):
        cands = doctor.sample_keywords(self.root, "projA")
        self.assertTrue(cands)
        self.assertRegex(cands[0], r"[\u4e00-\u9fff]")   # 不会再拿 "Part" 之类英文打头

    def test_resolve_repo_root_when_env_unset(self):
        old = os.environ.pop("KB_ROOT", None)
        try:
            root, src = doctor.resolve_kb_root(None)
        finally:
            if old is not None:
                os.environ["KB_ROOT"] = old
        self.assertEqual(os.path.normcase(root), os.path.normcase(str(Path(__file__).resolve().parent.parent)))
        self.assertIn("仓库根目录", src)

    def test_readonly_no_new_files(self):
        before = sorted(str(p.relative_to(self.root)) for p in Path(self.root).rglob("*"))
        rc, out = run_doctor("--kb-root", self.root)
        self.assertEqual(rc, 0, out)
        after = sorted(str(p.relative_to(self.root)) for p in Path(self.root).rglob("*"))
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main(verbosity=2)
