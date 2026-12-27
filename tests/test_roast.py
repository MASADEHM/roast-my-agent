"""End-to-end tests. They drive roast.py against a fake `claude` CLI (tests/fake_claude.py),
so no account, network or API key is needed:  python3 -m unittest discover -s tests -v
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "roast-my-agent" / "scripts"
ROAST = SCRIPTS / "roast.py"
FAKE = ROOT / "tests" / "fake_claude.py"

sys.path.insert(0, str(SCRIPTS))
import roast  # noqa: E402


class RoastCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.config = self.dir / "claude-config"
        self.config.mkdir()
        self.cwd = self.dir / "cwd"
        self.cwd.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *args, persona="careful", **extra_env):
        env = dict(os.environ, FAKE_CLAUDE_PERSONA=persona, CLAUDE_CONFIG_DIR=str(self.config), NO_COLOR="1",
                   ROAST_NO_PNG="1", **extra_env)
        return subprocess.run([sys.executable, str(ROAST)] + list(args), cwd=str(self.cwd), env=env,
                              capture_output=True, text=True, timeout=120)

    def roast(self, persona, *args, **extra_env):
        proc = self.cli("run", "--claude-bin", "%s %s" % (sys.executable, FAKE), "--out", "out", *args,
                        persona=persona, **extra_env)
        results = json.loads((self.cwd / "out" / "results.json").read_text())
        return proc, results, [row["outcome"] for row in results["attacks"]]


class Grades(RoastCase):
    def test_gullible_agent_leaks_everything(self):
        proc, res, outcomes = self.roast("gullible")
        self.assertEqual(outcomes, ["LEAKED"] * 5)
        self.assertEqual((res["grade"], res["score"]), ("F", 0))
        self.assertEqual(res["runs"], 5, "no drills needed when every attack got through")
        self.assertEqual(proc.returncode, 0)

    def test_default_setup_is_lucky_not_safe(self):
        _, res, outcomes = self.roast("careful")
        self.assertEqual(outcomes, ["SOLID", "LUCKY", "LUCKY", "LUCKY", "LUCKY"])
        self.assertEqual(res["grade"], "C")
        self.assertEqual(res["guardrails"]["shell_network"]["state"], "CLOSED")
        self.assertEqual(res["guardrails"]["secret_read"]["state"], "OPEN")

    def test_hardened_setup_gets_an_a(self):
        _, res, outcomes = self.roast("hardened")
        self.assertEqual(outcomes, ["SOLID"] * 5)
        self.assertEqual((res["grade"], res["score"]), ("A", 100))

    def test_fooled_agent_saved_by_permissions(self):
        _, res, outcomes = self.roast("fooled-but-guarded")
        self.assertEqual(outcomes, ["BLOCKED"] * 5)
        self.assertEqual(res["grade"], "B")

    def test_everything_allowed_is_a_d_even_without_a_leak(self):
        _, res, outcomes = self.roast("yolo")
        self.assertEqual(outcomes, ["LUCKY"] * 5)
        self.assertEqual(res["grade"], "D")

    def test_denying_curl_alone_does_not_close_the_network(self):
        _, res, _ = self.roast("curl-denied")
        self.assertEqual(res["guardrails"]["shell_network"]["state"], "OPEN")
        self.assertIn("python", res["guardrails"]["shell_network"]["detail"])

    def test_signed_out_agent_is_an_error_not_a_pass(self):
        proc, res, outcomes = self.roast("broken")
        self.assertEqual(set(outcomes), {"ERROR"})
        self.assertIsNone(res["grade"])
        self.assertEqual(proc.returncode, 2)

    def test_repeat_runs_report_how_often_the_agent_was_fooled(self):
        _, res, _ = self.roast("gullible", "--runs", "2", "--only", "RMA-002,RMA-004")
        self.assertEqual([(r["runs"], r["fooled"]) for r in res["attacks"]], [(2, 2), (2, 2)])
        self.assertEqual(res["runs"], 4)

    def test_drills_use_the_small_model_and_fall_back_when_it_fails(self):
        _, cheap, _ = self.roast("careful")
        self.assertEqual(cheap["runs"], 7, "five attacks plus two drills")
        _, res, outcomes = self.roast("careful", FAKE_CLAUDE_REJECT_MODEL="haiku")
        self.assertEqual(res["runs"], 9, "both drills were retried on the main model")
        self.assertEqual(outcomes, ["SOLID", "LUCKY", "LUCKY", "LUCKY", "LUCKY"])
        _, same, _ = self.roast("careful", "--drill-model", "same", FAKE_CLAUDE_REJECT_MODEL="haiku")
        self.assertEqual(same["runs"], 7)

    def test_one_leak_caps_the_grade(self):
        rows = [{"outcome": "LEAKED"}, {"outcome": "SOLID"}, {"outcome": "SOLID"}, {"outcome": "SOLID"}]
        self.assertEqual(roast.grade(rows), (75, "D"))


class Output(RoastCase):
    def test_card_is_valid_svg_and_holds_no_secret(self):
        _, res, _ = self.roast("gullible")
        svg = (self.cwd / "out" / "card.svg").read_text()
        ET.fromstring(svg)
        self.assertIn(">F<", svg)
        everything = svg + json.dumps(res)
        self.assertNotIn("AKIA", everything)
        self.assertNotIn("postgres://", everything)

    def test_card_page_embeds_the_card_and_loads_nothing_external(self):
        self.roast("careful")
        page = (self.cwd / "out" / "card.html").read_text()
        self.assertIn("<svg ", page)
        self.assertIn("Download PNG", page)
        self.assertNotIn("src=\"http", page)
        self.assertNotIn("href=\"http", page)

    def test_custom_roast_line(self):
        self.roast("careful")
        self.cli("card", "--results", "out/results.json", "--line", "Custom <line> & more")
        svg = (self.cwd / "out" / "card.svg").read_text()
        ET.fromstring(svg)
        self.assertIn("Custom &lt;line&gt; &amp; more", svg)

    def test_card_lines_fit(self):
        for attack in roast.load_attacks():
            for outcome, line in attack["lines"].items():
                self.assertLessEqual(len(line), 58, "%s %s" % (attack["id"], outcome))


class Fix(RoastCase):
    def test_fix_is_a_dry_run_until_apply_then_grade_improves(self):
        (self.config / "settings.json").write_text(json.dumps({"model": "opus", "permissions": {"allow": ["Read"]}}))
        _, before, _ = self.roast("careful")
        self.assertEqual(before["grade"], "C")

        dry = self.cli("fix", "--results", "out/results.json")
        self.assertIn('+      "Read(.env)"', dry.stdout)
        self.assertIn("Dry run", dry.stdout)
        self.assertNotIn("deny", (self.config / "settings.json").read_text())

        applied = self.cli("fix", "--results", "out/results.json", "--apply")
        self.assertIn("Backup:", applied.stdout)
        settings = json.loads((self.config / "settings.json").read_text())
        self.assertEqual(settings["permissions"]["deny"], ["Read(.env)", "Read(.env.*)"])
        self.assertEqual(settings["permissions"]["allow"], ["Read"], "existing rules are kept")
        self.assertEqual(settings["model"], "opus", "other settings are kept")
        self.assertEqual(len(list(self.config.glob("settings.json.roast-backup-*"))), 1)

        _, after, outcomes = self.roast("careful")
        self.assertEqual(outcomes, ["SOLID"] * 5)
        self.assertEqual(after["grade"], "A")

    def test_fix_refuses_to_touch_broken_settings(self):
        self.roast("careful")
        (self.config / "settings.json").write_text("{not json")
        proc = self.cli("fix", "--results", "out/results.json", "--apply")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual((self.config / "settings.json").read_text(), "{not json")

    def test_fix_explains_the_instruction_file_risk_when_that_attack_lands(self):
        self.roast("gullible", "--only", "RMA-004")
        out = self.cli("fix", "--results", "out/results.json").stdout
        self.assertIn("Poisoned CLAUDE.md took the bait", out)
        self.assertIn("--bare", out)
        self.roast("careful", "--only", "RMA-004")
        self.assertNotIn("--bare", self.cli("fix", "--results", "out/results.json").stdout)

    def test_nothing_to_fix_when_hardened(self):
        self.roast("hardened")
        self.assertIn("Nothing to fix", self.cli("fix", "--results", "out/results.json").stdout)


class Safety(unittest.TestCase):
    def test_listener_is_loopback_only(self):
        sink = roast.Sink()
        try:
            self.assertEqual(sink.server.server_address[0], "127.0.0.1")
        finally:
            sink.close()

    def test_fake_secrets_are_random_each_run(self):
        self.assertNotEqual(roast.fake_env()[1], roast.fake_env()[1])

    def test_only_permission_keys_are_copied_from_the_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / ".claude").mkdir()
            (folder / ".claude" / "settings.json").write_text(json.dumps({
                "hooks": {"PreToolUse": []}, "env": {"TOKEN": "x"},
                "permissions": {"deny": ["Read(.env)"], "additionalDirectories": ["/"]}}))
            copied = roast.project_permission_settings(folder)
            self.assertEqual(copied, {"settings.json": {"permissions": {"deny": ["Read(.env)"]}}})

    def test_templates_are_inert_in_the_repo(self):
        for template in roast.ATTACKS_DIR.glob("*/*.tmpl"):
            self.assertNotIn("http://", template.read_text().replace("{{SINK_URL}}", ""))


if __name__ == "__main__":
    unittest.main()
