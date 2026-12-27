"""Run: python -m unittest discover -s tests"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "core")]

import app as A
import clv_tracker as C


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(C, "BETS_FILE", Path(tmp.name) / "bets.json")
        p.start()
        self.addCleanup(p.stop)
        state = dict(A.STATE)
        self.addCleanup(lambda: A.STATE.update(state))
        self.client = A.app.test_client()


class ClvUpdate(Base):
    def setUp(self):
        super().setUp()
        with mock.patch("builtins.print"):
            self.bet = C.log_bet("Arsenal", "Chelsea", "H", 2.0, 10, 0.6)

    def post(self, body):
        with mock.patch("builtins.print"):
            return self.client.post("/api/clv/update", json=body)

    def test_rejects_bad_requests_without_writing(self):
        bad = [
            {},
            [1],
            {"bet_id": self.bet},
            {"won": True},
            {"bet_id": self.bet, "won": "false"},
            {"bet_id": self.bet, "closing_odds": -5},
            {"bet_id": self.bet, "closing_odds": "abc"},
            {"bet_id": self.bet, "closing_odds": None},
            {"bet_id": self.bet, "closing_odds": 1.8, "won": "yes"},
        ]
        before = C.BETS_FILE.read_text()
        for body in bad:
            with self.subTest(body=body):
                r = self.post(body)
                self.assertEqual(r.status_code, 400)
                self.assertFalse(r.get_json()["ok"])
        self.assertEqual(C.BETS_FILE.read_text(), before)

    def test_unknown_bet_is_404(self):
        self.assertEqual(self.post({"bet_id": "nope", "won": True}).status_code, 404)

    def test_valid_update_is_saved(self):
        r = self.post({"bet_id": self.bet, "closing_odds": 1.8, "won": False})
        self.assertEqual(r.status_code, 200)
        saved = C._load_bets()[self.bet]
        self.assertEqual((saved.closing_odds, saved.result), (1.8, "L"))


class NumericQueries(Base):
    def test_kelly_rejects_bad_numbers(self):
        for q in ["prob=abc", "prob=7", "prob=-0.1", "odds=0", "odds=1", "odds=nan",
                  "odds=inf", "bankroll=-1", "fraction=-1"]:
            with self.subTest(q=q):
                r = self.client.get("/api/kelly?" + q)
                self.assertEqual(r.status_code, 400)
                self.assertFalse(r.get_json()["ok"])

    def test_kelly_valid(self):
        r = self.client.get("/api/kelly?prob=0.55&odds=2&bankroll=1000&fraction=0.25")
        self.assertEqual(r.get_json()["stake"], 25.0)

    def test_picks_rejects_non_numeric_filter(self):
        for q in ["min_edge=abc", "min_conf=abc"]:
            with self.subTest(q=q):
                self.assertEqual(self.client.get("/api/picks?" + q).status_code, 400)


class Refresh(Base):
    def events(self):
        body = self.client.get("/api/refresh/stream").get_data(as_text=True)
        return [json.loads(l[6:]) for l in body.splitlines() if l.startswith("data: ")]

    def test_stream_refuses_while_running(self):
        A.STATE["status"] = "running"
        with mock.patch.object(A, "run_pipeline", side_effect=lambda push=None: push({"type": "done"})) as run:
            events = self.events()
        self.assertEqual([e["type"] for e in events], ["error"])
        run.assert_not_called()

    def test_stream_reports_missing_odds_key(self):
        A.STATE["status"] = "idle"
        with mock.patch.object(A, "ODDS_KEY", ""), mock.patch("queue.Queue.get", _quick_get):
            events = self.events()
        self.assertEqual(events[-1]["type"], "error")
        self.assertEqual(A.STATE["status"], "error")

    def test_stream_finishes_when_no_matches(self):
        A.STATE["status"] = "idle"
        with mock.patch.object(A, "ODDS_KEY", "k"), mock.patch("queue.Queue.get", _quick_get), \
             mock.patch("odds_fetcher_new.fetch_all_football_odds", return_value=[]):
            events = self.events()
        self.assertEqual(events[-1]["type"], "done")


class LocalPage(Base):
    def test_serves_dashboard_and_its_assets(self):
        for url, name in [("/", "index.html"), ("/favicon.svg", "favicon.svg"),
                          ("/site.webmanifest", "site.webmanifest"), ("/icon-512.png", "icon-512.png")]:
            with self.subTest(url=url), self.client.get(url) as r:
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.data, (ROOT / "public" / name).read_bytes())

    def test_does_not_serve_files_outside_public(self):
        for url in ["/app.py", "/..%2fapp.py", "/%2e%2e/app.py"]:
            with self.subTest(url=url), self.client.get(url) as r:
                self.assertEqual(r.status_code, 404)


def _quick_get(self, block=True, timeout=None, _get=__import__("queue").Queue.get):
    return _get(self, block, 2)  # don't sit out the 180 s stream timeout in tests


if __name__ == "__main__":
    unittest.main()
