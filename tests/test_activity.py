import io
import json
import sys
import tempfile
import unittest
import urllib.error
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import activity as a  # noqa: E402


def days(end=date(2027, 1, 3), length=365, active=None):
    active = active or {}
    first = end - timedelta(days=length - 1)
    return [(first + timedelta(days=i), active.get(first + timedelta(days=i), 0)) for i in range(length)]


def user(items):
    return {"login": a.LOGIN, "contributionsCollection": {"contributionCalendar": {"weeks": [
        {"contributionDays": [{"date": d.isoformat(), "contributionCount": n} for d, n in items]}]}}}


def reply(payload):
    response = mock.MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps(payload).encode()
    return lambda *args, **kwargs: response


class Streaks(unittest.TestCase):
    def test_no_activity(self):
        self.assertEqual(a.streaks(days()), (0, 0))

    def test_open_day_keeps_streak(self):
        d = date(2027, 1, 3)
        self.assertEqual(a.streaks(days(d, active={d - timedelta(1): 2, d - timedelta(2): 1})), (2, 2))

    def test_two_empty_days_end_streak(self):
        d = date(2027, 1, 3)
        self.assertEqual(a.streaks(days(d, active={d - timedelta(2): 2, d - timedelta(3): 1})), (0, 2))

    def test_one_day_gap_splits(self):
        d = date(2027, 1, 3)
        self.assertEqual(a.streaks(days(d, active={d: 1, d - timedelta(2): 1, d - timedelta(3): 1})), (1, 2))

    def test_new_year(self):
        active = {date(2026, 12, 30): 1, date(2026, 12, 31): 1, date(2027, 1, 1): 1, date(2027, 1, 2): 1}
        self.assertEqual(a.streaks(days(date(2027, 1, 2), active=active)), (4, 4))


class Calendar(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(len(a.parse_calendar(user(days()))), 365)

    def test_empty_duplicate_and_gap(self):
        good = days()
        for bad in ([], good[:10] + [good[9]] + good[10:], good[:10] + good[11:], good[:20]):
            with self.assertRaises(a.ActivityError):
                a.parse_calendar(user(bad))

    def test_positions_keep_weekday(self):
        for col, row, day, _ in a.columns(days()):
            self.assertEqual(row, (day.weekday() + 1) % 7)


class Api(unittest.TestCase):
    def call(self, opener):
        return a.graphql("q", {"login": a.LOGIN}, "segredo-de-teste", opener)

    def test_graphql_error_with_http_200(self):
        with self.assertRaisesRegex(a.ActivityError, "FORBIDDEN"):
            self.call(reply({"errors": [{"type": "FORBIDDEN", "message": "x"}]}))

    def test_wrong_login(self):
        with self.assertRaises(a.ActivityError):
            self.call(reply({"data": {"user": {"login": "outra-conta"}}}))

    def test_rate_limit_and_network(self):
        limit = mock.Mock(side_effect=urllib.error.HTTPError("u", 403, "x", {}, io.BytesIO()))
        network = mock.Mock(side_effect=urllib.error.URLError("x"))
        for opener, text in ((limit, "limite"), (network, "rede")):
            with self.assertRaisesRegex(a.ActivityError, text) as caught:
                self.call(opener)
            self.assertNotIn("segredo", str(caught.exception))

    def test_languages_paginate_and_exclude(self):
        def repo(name, size, archived=False):
            return {"name": name, "isArchived": archived, "languages": {"edges": [{"size": size, "node": {"name": "Python"}}]}}
        pages = [
            {"repositories": {"pageInfo": {"hasNextPage": True, "endCursor": "p2"}, "nodes": [repo("um", 10), repo(a.LOGIN, 999)]}},
            {"repositories": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [repo("dois", 5), repo("velho", 999, True)]}},
        ]
        seen = []
        result = a.fetch_languages(a.LOGIN, "t", lambda q, v, t: (seen.append(v["after"]), pages[len(seen) - 1])[1])
        self.assertEqual((result, seen), ({"Python": 15}, [None, "p2"]))

    def test_shares_use_one_total(self):
        items = a.shares({c: 10 for c in "abcdefg"})
        self.assertAlmostEqual(sum(value for _, value in items), 100)
        self.assertIsNone(items[-1][0])
        self.assertEqual(a.shares({}), [])


class Output(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for name in ("README.md", "README.en.md"):
            (self.root / name).write_text(f"antes\n{a.START}\n{a.END}\ndepois\n", "utf-8")

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_second_run_changes_nothing(self):
        data = days(active={date(2026, 11, 2): 3, date(2026, 11, 3): 9})
        self.assertEqual(len(a.build(self.root, data, {"Python": 10})), 11)
        first = self.snapshot()
        self.assertEqual(a.build(self.root, data, {"Python": 10}), [])
        self.assertEqual(self.snapshot(), first)
        self.assertEqual(first["README.md"].decode().count("Sequência atual"), 1)

    def test_svgs_are_valid_and_scriptless(self):
        for data in (days(), days(active={date(2026, 3, 1) + timedelta(3 * i): i % 7 for i in range(90)})):
            for animated in (True, False):
                text = a.svg(data, "dark", "pt", animated)
                root = ET.fromstring(text)
                cells = [e for e in root if e.tag.endswith("rect")]
                self.assertEqual(len(cells), 365)
                self.assertNotIn("<script", text)
                self.assertEqual("animate" in text, animated)

    def test_failure_preserves_files(self):
        a.build(self.root, days(active={date(2026, 11, 2): 3}), {})
        before = self.snapshot()
        errors = io.StringIO()
        with mock.patch.dict("os.environ", {"GITHUB_TOKEN": "segredo-de-teste"}), \
                mock.patch.object(a, "graphql", side_effect=a.ActivityError("falha de rede")), redirect_stderr(errors):
            self.assertEqual(a.main(self.root), 1)
        self.assertEqual(self.snapshot(), before)
        self.assertIn("2027-01-03", errors.getvalue())
        self.assertNotIn("segredo", errors.getvalue())

    def test_missing_marker_writes_nothing(self):
        (self.root / "README.en.md").write_text("sem marcadores", "utf-8")
        before = self.snapshot()
        with self.assertRaises(a.ActivityError):
            a.build(self.root, days(), {})
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
