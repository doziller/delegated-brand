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
    LIST = 'x-brand-approvers: ["human:anna-hessling", "human:claudia-wendt", "process:hessling-copy-lint"]\n'

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bundle = copy_example(self.tmp)
        self.index = self.bundle / "index.md"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def approve(self, by, at=None):
        return subprocess.run([sys.executable, str(REPO / "scripts/approve.py"), str(self.bundle / self.RULE),
                               "--by", by, *(["--at", at] if at else [])],
                              capture_output=True, text=True, check=True)

    def assert_result(self, *expected):
        """No errors, and exactly the expected warnings."""
        errors, warnings = check(self.bundle.resolve())
        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), len(expected), warnings)
        for text, warning in zip(expected, warnings):
            self.assertIn(text, warning)

    def test_unknown_person_or_process_warns(self):
        edit(self.bundle / self.RULE, "8 %", "30 %")
        for by in ("human:nobody-exists", "process:unknown"):
            with self.subTest(by=by):
                self.assertIn("not verified", self.approve(by, "2027-01-01T00:00:00Z").stdout)
                self.assert_result(f"latest approval is by {by}")

    def test_known_names_pass_even_when_forged(self):
        # The documented limit of this check: a known name is enough.
        edit(self.bundle / self.RULE, "8 %", "30 %")
        for by in ("human:tobias-renner", "human:claudia-wendt", "process:hessling-copy-lint"):
            with self.subTest(by=by):
                self.approve(by, "2027-01-01T00:00:00Z")
                self.assert_result()

    def test_rule_owner_passes_only_on_own_rule(self):
        self.approve("human:lars-becker")
        self.assert_result("latest approval is by human:lars-becker")
        edit(self.bundle / self.RULE, "status: stable", 'x-brand-owner: "human:lars-becker"\nstatus: stable')
        self.approve("human:lars-becker", "2027-01-01T00:00:00Z")
        self.assert_result()

    def test_only_the_latest_approval_counts(self):
        self.approve("human:nobody-exists", "2027-01-01T00:00:00Z")
        self.approve("human:anna-hessling", "2027-01-02T00:00:00Z")
        self.assert_result()
        self.approve("human:nobody-exists", "2027-01-03T00:00:00Z")
        self.assert_result("latest approval is by human:nobody-exists")

    def test_team_owner_without_list_says_not_checked(self):
        edit(self.index, 'x-brand-owner: "human:tobias-renner"', 'x-brand-owner: "team:brand"')
        edit(self.index, self.LIST, "")
        warnings = check(self.bundle.resolve())[1]
        self.assertTrue(any("not checked" in w and "team" in w for w in warnings), warnings)

    def test_missing_owner_and_list_says_not_checked(self):
        edit(self.index, 'x-brand-owner: "human:tobias-renner"\n', "")
        edit(self.index, self.LIST, "")
        warnings = check(self.bundle.resolve())[1]
        self.assertTrue(any("x-brand-owner is missing" in w for w in warnings), warnings)

    def test_malformed_list_fails(self):
        edit(self.index, self.LIST, 'x-brand-approvers: "human:anna-hessling"\n')
        self.assertTrue(any("x-brand-approvers" in e for e in check(self.bundle.resolve())[0]))


class Codeowners(unittest.TestCase):
    def test_patterns(self):
        rule = "bundle/glossary/claims/food.md"
        cases = {
            "": False,
            "# /bundle/ @a": False,
            "/bundle/ @your-brand-lead": False,
            "/bundle/": False,
            "/bundle/ @a": True,
            "/bundle @a": True,
            "bundle/ @a": True,
            "/bundle/** @org/brand": True,
            "/bundle/** @a # comment": True,
            "* brand@hessling.example": True,
            "*.md @a": True,
            "**/claims/ @a": True,
            "claims/ @a": True,
            "/b*/ @a": True,
            "/bundle/*/claims/ @a": True,
            "/bundle/glossary/claims/ @legal": True,
            "/bundle/* @a": False,
            "/bundle/*.md @a": False,
            "/glossary/ @a": False,
            "/bundle/tokens.json @a": False,
            "/bundle-old/ @a": False,
            "/Bundle/ @a": False,
            "!/bundle/ @a": False,
            "/[b]undle/ @a": False,
            "* @a\n/bundle/": False,
            "/bundle/\n* @a": True,
            "/bundle/glossary/ @a\n/bundle/glossary/claims/": False,
            "/bundle/ @a\n/bundle/glossary/color/": True,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(codeowners_covers(text, rule), expected)
        self.assertTrue(codeowners_covers("docs/* @a", "docs/start.md"))
        self.assertFalse(codeowners_covers("docs/* @a", "docs/build/start.md"))

    def test_warning_counts_uncovered_rules(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td).resolve()
            bundle = copy_example(tmp)
            self.assertEqual(codeowners_warnings(bundle), [])  # neither .git nor .github
            (tmp / ".github").mkdir()
            self.assertIn("missing", codeowners_warnings(bundle)[0])
            owners = tmp / ".github/CODEOWNERS"
            owners.write_text("/example/tokens.json @a\n", encoding="utf-8")
            self.assertEqual(len(codeowners_warnings(bundle)), 1)
            owners.write_text("/example/ @a\n/example/facts.md\n", encoding="utf-8")
            self.assertIn("no owner for 1 of", codeowners_warnings(bundle)[0])
            owners.write_text("/example/ @a\n", encoding="utf-8")
            self.assertEqual(codeowners_warnings(bundle), [])
            template = tmp / "bundle"
            shutil.copytree(REPO / "bundle", template)
            owners.unlink()
            self.assertEqual(codeowners_warnings(template), [])

    def test_command_line_reports_it_and_strict_fails(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td).resolve()
            bundle = copy_example(tmp)
            (tmp / ".github").mkdir()

            def run(*extra):
                return subprocess.run([sys.executable, str(REPO / "scripts/check_bundle.py"), str(bundle), *extra],
                                      capture_output=True, text=True)
            self.assertEqual(run().returncode, 0)
            self.assertIn("0 error(s), 1 warning(s)", run().stdout)
            self.assertEqual(run("--strict").returncode, 1)
            (tmp / ".github/CODEOWNERS").write_text("* @a\n", encoding="utf-8")
            self.assertEqual(run("--strict").returncode, 0)


if __name__ == "__main__":
    unittest.main()
