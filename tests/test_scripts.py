"""Regression tests for the bundle scripts. Run: python -m unittest discover tests"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from check_bundle import check  # noqa: E402
from export_public import MARKER, export, unsafe_target  # noqa: E402


def copy_example(tmp: Path) -> Path:
    target = tmp / "example"
    shutil.copytree(REPO / "example", target)
    return target


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"{old!r} not in {path}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


class CheckBundle(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bundle = copy_example(self.tmp)
        # A frozen copy of Brass from before its 2026-12-27 narrowing: legacy token
        # fingerprint, no conditions. These tests change it; the example stays as it is.
        shutil.copy(REPO / "tests/fixtures/brass_legacy.md", self.bundle / "glossary/color/brass.md")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def errors(self):
        return check(self.bundle.resolve())[0]

    def test_example_and_template_pass(self):
        self.assertEqual(self.errors(), [])
        self.assertEqual(check((REPO / "bundle").resolve())[0], [])

    def test_shipped_example_and_template_pass_strict(self):
        # What a release ships: no errors and no warnings in either bundle.
        for root in (REPO / "example", REPO / "bundle"):
            with self.subTest(bundle=root.name):
                self.assertEqual(check(root.resolve()), ([], []))

    def test_changed_approved_rule_fails(self):
        edit(self.bundle / "glossary/color/brass.md", "Never as a background.", "Fine as a background.")
        self.assertTrue(any("content hash differs" in e for e in self.errors()))

    def test_changed_frontmatter_fails(self):
        edit(self.bundle / "glossary/color/brass.md", "x-brand-rule-type: limit", "x-brand-rule-type: preference")
        self.assertTrue(any("brass.md" in e for e in self.errors()))

    def test_regenerated_after_approval_fails(self):
        edit(self.bundle / "glossary/color/paper.md",
             'generated: { by: "human:tobias-renner", at: "2026-10-20T09:15:00Z" }',
             'generated: { by: "hessling-quote-assistant/v2", at: "2027-01-12T08:15:00Z" }')
        self.assertTrue(any("regenerated after its latest approval" in e for e in self.errors()))

    def test_reapproval_restores_pass(self):
        rule = self.bundle / "glossary/color/brass.md"
        edit(rule, "Never as a background.", "Never as a page background.")
        subprocess.run([sys.executable, str(REPO / "scripts/approve.py"), str(rule),
                        "--by", "human:tobias-renner", "--at", "2026-12-12T12:00:00Z"], check=True,
                       capture_output=True)
        self.assertEqual(self.errors(), [])

    def test_primitive_token_reference_fails(self):
        edit(self.bundle / "glossary/type/headline.md", "x-brand-token: font.headline",
             "x-brand-token: primitive.color.brass-500")
        self.assertTrue(any("is a primitive" in e for e in self.errors()))

    def test_missing_token_fails(self):
        edit(self.bundle / "glossary/type/headline.md", "x-brand-token: font.headline", "x-brand-token: font.missing")
        self.assertTrue(any("does not exist" in e for e in self.errors()))

    def test_derived_with_rule_type_fails(self):
        edit(self.bundle / "signals/dealer-survey.md", "x-brand-knowledge: derived",
             "x-brand-knowledge: derived\nx-brand-rule-type: principle")
        self.assertTrue(any("derived knowledge" in e for e in self.errors()))

    def test_bad_owner_fails(self):
        edit(self.bundle / "glossary/voice/trade-voice.md", 'x-brand-owner: "human:lars-becker"', 'x-brand-owner: "lars"')
        self.assertTrue(any("x-brand-owner" in e for e in self.errors()))

    def test_demoted_approved_rule_warns(self):
        rule = self.bundle / "glossary/color/brass.md"
        edit(rule, "status: stable", "status: draft")
        edit(rule, "Never as a background.", "Fine as a background.")
        errors, warnings = check(self.bundle.resolve())
        self.assertEqual(errors, [])
        self.assertTrue(any("draft with earlier approvals" in w for w in warnings))

    def test_moved_review_date_fails(self):
        edit(self.bundle / "glossary/behaviour/when-no-one-answers.md",
             'stale_after: "2027-05-01T00:00:00Z"', 'stale_after: "2029-05-01T00:00:00Z"')
        self.assertTrue(any("when-no-one-answers.md" in e and "content hash differs" in e for e in self.errors()))

    def test_retired_rule_set_back_to_stable_fails(self):
        rule = self.bundle / "glossary/color/brass.md"
        subprocess.run([sys.executable, str(REPO / "scripts/approve.py"), str(rule),
                        "--by", "human:tobias-renner", "--at", "2026-12-12T12:00:00Z", "--status", "deprecated"],
                       check=True, capture_output=True)
        self.assertEqual(self.errors(), [])
        edit(rule, "status: deprecated", "status: stable")
        self.assertTrue(any("brass.md" in e and "content hash differs" in e for e in self.errors()))

    def test_retired_stub_set_back_to_stable_fails(self):
        edit(self.bundle / "glossary/color/signal-red.md", "status: deprecated", "status: stable")
        self.assertTrue(any("signal-red.md" in e and "content hash differs" in e for e in self.errors()))

    def test_unapproved_retirement_warns(self):
        rule = self.bundle / "glossary/color/signal-red.md"
        text = rule.read_text(encoding="utf-8")
        start = text.index("verified:\n")
        end = text.index("\n", text.index("  - {", start)) + 1
        rule.write_text(text[:start] + text[end:], encoding="utf-8")
        errors, warnings = check(self.bundle.resolve())
        self.assertEqual(errors, [])
        self.assertTrue(any("signal-red.md" in w and "retirement was never approved" in w for w in warnings))

    def test_quoted_and_native_timestamps_hash_the_same(self):
        from brandlib import content_hash
        rule = self.bundle / "glossary/behaviour/when-no-one-answers.md"
        before = content_hash(rule)
        edit(rule, 'stale_after: "2027-05-01T00:00:00Z"', "stale_after: 2027-05-01T02:00:00+02:00")
        self.assertEqual(content_hash(rule), before)

    def test_yaml_12_reads_yes_as_text(self):
        from brandlib import split
        rule = self.bundle / "glossary/color/brass.md"
        edit(rule, "tags: [color]", "tags: [color]\nx-test: yes")
        self.assertEqual(split(rule)[0]["x-test"], "yes")

    def warnings(self):
        return check(self.bundle.resolve())[1]

    def set_token(self, path: str, value: str) -> None:
        tokens_file = self.bundle / "tokens.json"
        data = json.loads(tokens_file.read_text(encoding="utf-8"))
        node = data
        for key in path.split("."):
            node = node[key]
        node["$value"] = value
        tokens_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def test_unchanged_tokens_give_no_token_warning(self):
        self.assertFalse(any("token value" in w for w in self.warnings()))

    def test_changed_token_value_warns(self):
        self.set_token("primitive.color.brass-500", "#7a5c2e")
        errors, warnings = check(self.bundle.resolve())
        self.assertEqual(errors, [])
        self.assertTrue(any("brass.md" in w and "token value" in w for w in warnings))
        self.assertFalse(any("paper.md" in w and "token value" in w for w in warnings))

    def test_changed_dependency_warns(self):
        self.set_token("primitive.color.paper-50", "#ffffff")
        warnings = self.warnings()
        self.assertTrue(any("brass.md" in w and "token value" in w for w in warnings))
        self.assertTrue(any("paper.md" in w and "token value" in w for w in warnings))

    def test_missing_dependency_fails(self):
        edit(self.bundle / "glossary/type/headline.md", "x-brand-token: font.headline",
             "x-brand-token: font.headline\nx-brand-token-depends: [color.missing]")
        self.assertTrue(any("x-brand-token-depends" in e and "does not exist" in e for e in self.errors()))

    def test_reapproval_records_new_token_values(self):
        self.set_token("primitive.color.brass-500", "#7a5c2e")
        subprocess.run([sys.executable, str(REPO / "scripts/approve.py"), str(self.bundle / "glossary/color/brass.md"),
                        "--by", "human:tobias-renner", "--at", "2026-12-13T09:00:00Z"], check=True, capture_output=True)
        self.assertFalse(any("brass.md" in w and "token value" in w for w in self.warnings()))

    def test_approval_without_token_record_warns(self):
        rule = self.bundle / "glossary/color/paper.md"
        text = rule.read_text(encoding="utf-8")
        start = text.rindex(", x-brand-token-seen:")  # the latest approval
        end = text.index(" }", start)
        rule.write_text(text[:start] + text[end:], encoding="utf-8")
        self.assertTrue(any("paper.md" in w and "does not record the token values" in w for w in self.warnings()))

    def test_bad_vocabulary_fails(self):
        edit(self.bundle / "glossary/imagery/workshop-light.md", "x-brand-rule-type: preference",
             "x-brand-rule-type: maybe")
        self.assertTrue(any("x-brand-rule-type" in e for e in self.errors()))


class ExportPublic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.out = cls.tmp / "public"
        cls.hidden, cls.removed_tokens = export((REPO / "example").resolve(), cls.out)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_internal_concept_left_out(self):
        self.assertFalse((self.out / "glossary/principles/who-decides.md").exists())
        self.assertTrue((self.out / "glossary/principles/exact-over-warm.md").exists())

    def test_no_links_to_left_out_concepts(self):
        for md in self.out.rglob("*.md"):
            self.assertNotIn("who-decides.md", md.read_text(encoding="utf-8"), md)

    def test_table_row_keeps_public_content(self):
        index = (self.out / "index.md").read_text(encoding="utf-8")
        self.assertIn("A quote, order, payment or warranty action", index)
        self.assertIn("when-no-one-answers.md", index)

    def test_logs_left_out(self):
        self.assertEqual(list(self.out.rglob("log.md")), [])

    def test_internal_tokens_left_out(self):
        tokens = json.loads((self.out / "tokens.json").read_text(encoding="utf-8"))
        self.assertNotIn("brand-accent-proposal", tokens["color"])
        self.assertIn("brand-accent", tokens["color"])
        self.assertGreaterEqual(self.removed_tokens, 1)

    def test_marker_written(self):
        self.assertTrue((self.out / MARKER).exists())

    def test_export_still_passes_check(self):
        self.assertEqual(check(self.out.resolve())[0], [])


if __name__ == "__main__":
    unittest.main()


class ExportTargetSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bundle = copy_example(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_refuses_parent_of_bundle(self):
        self.assertIsNotNone(unsafe_target(self.bundle.resolve(), self.tmp.resolve()))
        with self.assertRaises(ValueError):
            export(self.bundle.resolve(), self.tmp.resolve())
        self.assertTrue((self.bundle / "index.md").exists())

    def test_refuses_target_inside_bundle(self):
        self.assertIsNotNone(unsafe_target(self.bundle.resolve(), (self.bundle / "out").resolve()))

    def test_refuses_foreign_non_empty_folder(self):
        other = self.tmp / "other"
        other.mkdir()
        (other / "keep.txt").write_text("important")
        with self.assertRaises(ValueError):
            export(self.bundle.resolve(), other.resolve())
        self.assertTrue((other / "keep.txt").exists())

    def test_replaces_its_own_earlier_export(self):
        out = (self.tmp / "public").resolve()
        export(self.bundle.resolve(), out)
        export(self.bundle.resolve(), out)
        self.assertTrue((out / "index.md").exists())
