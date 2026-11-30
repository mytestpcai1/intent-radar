"""Unit & export tests for IntentRadar."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import intent_radar  # noqa: E402


class TestIntentRadar(unittest.TestCase):
    def test_scoring_high_intent(self):
        score, signals = intent_radar.score_text(
            "Looking for a tool to automate invoice extraction — willing to pay",
            "Frustrated with manual work in Excel.",
            engagement=12,
        )
        self.assertGreaterEqual(score, 60)
        self.assertIn("willing_to_pay", signals)
        self.assertIn("looking_for_tool", signals)
        self.assertIn("pain_point", signals)

    def test_scoring_zero_intent(self):
        score, signals = intent_radar.score_text("Just released v1.0 of my blog", "Nothing else", engagement=0)
        self.assertEqual(score, 0)
        self.assertEqual(signals, [])

    def test_export_reports(self):
        lead = intent_radar.IntentLead(
            id="hn:123",
            source="HackerNews",
            title="Need a script for CSV cleanup",
            url="https://news.ycombinator.com/item?id=123",
            score=48,
            matched_signals=["hire_build", "pain_point"],
            engagement=10,
            snippet="Tedious manual work",
            created_utc="2026-11-30 18:00 UTC",
        )
        with tempfile.TemporaryDirectory() as tmp:
            paths = intent_radar.export_reports([lead], Path(tmp))
            for key in ("json", "csv", "md", "html"):
                self.assertTrue(paths[key].exists())
            html_text = paths["html"].read_text(encoding="utf-8")
            self.assertIn("Need a script for CSV cleanup", html_text)
            self.assertIn("exportCsv()", html_text)
            self.assertIn("filterRows()", html_text)


if __name__ == "__main__":
    unittest.main()
