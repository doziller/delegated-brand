"""Tests for who may approve: named approvers and CODEOWNERS. Run: python -m unittest discover tests"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from check_bundle import check, codeowners_covers, codeowners_warnings  # noqa: E402


def copy_example(tmp: Path) -> Path:
    target = tmp / "example"
    shutil.copytree(REPO / "example", target)
    return target


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{old!r} not in {path}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


class Approvers(unittest.TestCase):
    """The name in an approval is self-declared. These checks catch mistakes, not forgeries."""

    RULE = "glossary/principles/who-decides.md"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bundle = copy_example(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def approve(self, by):
        return subprocess.run([sys.executable, str(REPO / "scripts/approve.py"), str(self.bundle / self.RULE),
                               "--by", by], capture_output=True, text=True, check=True)

    def hits(self):
        return [w for w in check(self.bundle.resolve())[1] if w.startswith(self.RULE) and "latest approval" in w]

    def test_unknown_approver_warns(self):
        edit(self.bundle / self.RULE, "8 %", "30 %")
        self.assertIn("not verified", self.approve("human:nobody-exists").stdout)
        self.assertEqual(len(self.hits()), 1)

    def test_owner_and_listed_approver_pass(self):
        for by in ("human:tobias-renner", "human:claudia-wendt"):
            with self.subTest(by=by):
                self.approve(by)
                self.assertEqual(self.hits(), [])

    def test_rule_owner_passes_only_on_own_rule(self):
        self.approve("human:lars-becker")
        self.assertEqual(len(self.hits()), 1)
        edit(self.bundle / self.RULE, "status: stable", 'x-brand-owner: "human:lars-becker"\nstatus: stable')
        self.approve("human:lars-becker")
        self.assertEqual(self.hits(), [])

    def test_team_owner_without_list_is_unknown(self):
        index = self.bundle / "index.md"
        edit(index, 'x-brand-owner: "human:tobias-renner"', 'x-brand-owner: "team:brand"')
        self.approve("human:someone")
        self.assertEqual(len(self.hits()), 1)
        edit(index, 'x-brand-approvers: ["human:anna-hessling", "human:claudia-wendt"]\n', "")
        self.assertEqual(self.hits(), [])

    def test_malformed_list_fails(self):
        edit(self.bundle / "index.md", '["human:anna-hessling", "human:claudia-wendt"]', '"human:anna-hessling"')
        self.assertTrue(any("x-brand-approvers" in e for e in check(self.bundle.resolve())[0]))


class Codeowners(unittest.TestCase):
    def test_entries(self):
        cases = {
            "": False,
            "# /bundle/ @brand": False,
            "/bundle/ @your-brand-lead": False,
            "/bundle/": False,
            "/bundle/ @brand": True,
            "bundle/** @org/brand": True,
            "* brand@hessling.example": True,
            "*.md @brand": True,
            "/bundle/glossary/claims/ @legal": True,
            "/example/ @brand": False,
            "/bundle-old/ @brand": False,
            "* @brand\n/bundle/": False,
            "/bundle/ @brand # comment": True,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(codeowners_covers(text, "bundle"), expected)
        self.assertTrue(codeowners_covers("/brand/rules/ @brand", "brand/rules/bundle"))

    def test_warning_needs_a_repository_and_approvals(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td).resolve()
            bundle = copy_example(tmp)
            self.assertEqual(codeowners_warnings(bundle), [])
            (tmp / ".github").mkdir()
            self.assertEqual(len(codeowners_warnings(bundle)), 1)
            (tmp / ".github/CODEOWNERS").write_text("/example/ @brand\n", encoding="utf-8")
            self.assertEqual(codeowners_warnings(bundle), [])
            template = tmp / "bundle"
            shutil.copytree(REPO / "bundle", template)
            self.assertEqual(codeowners_warnings(template), [])


if __name__ == "__main__":
    unittest.main()
