"""Offline unit tests; no GitHub credentials or network required."""
import datetime as dt
import unittest
from unittest.mock import patch
import radar


class RadarV02Tests(unittest.TestCase):
    def test_windows_do_not_overlap_or_drop_days(self):
        start = dt.date(2026, 8, 31)
        end = dt.date(2026, 11, 29)
        halves = radar.halves(start, end)
        self.assertEqual(halves[0][0], start)
        self.assertEqual(halves[1][1], end)
        self.assertEqual(halves[0][1] + dt.timedelta(days=1), halves[1][0])

    def test_single_day_has_no_split(self):
        day = dt.date(2026, 11, 29)
        self.assertEqual(radar.halves(day, day), [])

    def test_zero_stars_and_readme_only_match(self):
        repo = {"full_name": "acme/comfyui-special-nodes", "description": "",
                "topics": [], "stargazers_count": 0}
        points, kinds, useful, excerpts = radar.relevance(
            repo, "MiniMax H3 with first frame reference and audio continuity."
        )
        self.assertTrue(useful)
        self.assertGreater(points, 35)
        self.assertIn("audio", kinds)
        self.assertIn("continuity", kinds)
        self.assertTrue(excerpts)

    def test_irrelevant_stars_are_not_a_match(self):
        repo = {"full_name": "acme/popular-other", "description": "Generic tool",
                "topics": [], "stargazers_count": 5000}
        self.assertFalse(radar.relevance(repo)[2])

    def test_known_repository_first_seen_is_baseline(self):
        repo = {"full_name": "acme/h3-node", "id": 1,
                "html_url": "https://github.com/acme/h3-node",
                "description": "H3 video tool", "default_branch": "main",
                "stargazers_count": 0, "pushed_at": "2026-11-29T00:00:00Z"}
        class ClientMock:
            def get(self, path, **kwargs):
                if "/commits/" in path:
                    return {"sha": "abc"}
                return {"content": "TUluaU1heCBIMyBjaGFpbmluZw=="}  # MiniMax H3 chaining
        item, event = radar.observe(repo, None, ClientMock(), {"acme/h3-node"}, [], [])
        self.assertEqual(item["score"] >= 35, True)
        self.assertEqual(event["event"], "baseline_known")

    def test_unchanged_sha_does_not_create_event(self):
        repo = {"full_name": "acme/h3-node", "id": 1,
                "description": "H3 video tool", "default_branch": "main",
                "stargazers_count": 0, "pushed_at": "2026-11-29T00:00:00Z"}
        old = {"name": "acme/h3-node", "sha": "abc",
               "pushed_at": repo["pushed_at"], "readme_hash": "x",
               "status": "active", "score": 40, "capabilities": []}
        class ClientMock:
            def get(self, *args, **kwargs):
                raise AssertionError("No GitHub call needed for unchanged SHA")
        item, event = radar.observe(repo, old, ClientMock(), set(), [], [])
        self.assertIsNone(event)
        self.assertEqual(item["sha"], "abc")


if __name__ == "__main__":
    unittest.main()
