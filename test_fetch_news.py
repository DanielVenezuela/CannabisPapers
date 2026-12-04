import unittest
from datetime import datetime, timezone
from io import BytesIO
from urllib.error import HTTPError
from unittest.mock import patch

from scripts.fetch_news import (
    MAX_NEWS_ITEMS,
    build_request_url,
    collect_news,
    parse_articles,
    request_json,
    scheduled_run_is_due,
)


class ParseArticlesTests(unittest.TestCase):
    def test_keeps_source_link_and_date_without_article_body(self):
        payload = {
            "articles": [
                {
                    "title": "Cannabis policy update",
                    "url": "https://example.com/news/cannabis",
                    "domain": "example.com",
                    "seendate": "20261204T090000Z",
                    "language": "English",
                    "socialimage": "https://example.com/photo.jpg",
                }
            ]
        }

        result = parse_articles(payload, "en")

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["source"], "example.com")
        self.assertEqual(result[0]["published_at"], "2026-12-04T09:00:00Z")
        self.assertNotIn("socialimage", result[0])

    def test_ignores_entries_without_an_https_article_url(self):
        payload = {
            "articles": [
                {"title": "Missing link", "url": ""},
                {"title": "Unsafe link", "url": "javascript:alert(1)"},
            ]
        }

        self.assertEqual(parse_articles(payload, "es"), [])

    def test_rejects_an_unexpected_api_response_shape(self):
        with self.assertRaises(ValueError):
            parse_articles({}, "en")

    def test_surfaces_rate_limit_and_retry_after(self):
        error = HTTPError(
            "https://api.gdeltproject.org/",
            429,
            "Too Many Requests",
            {"Retry-After": "60"},
            BytesIO(b"rate limited"),
        )
        with patch("scripts.fetch_news.urlopen", side_effect=error):
            with self.assertRaisesRegex(RuntimeError, "HTTP 429.*Retry-After: 60"):
                request_json("https://api.gdeltproject.org/")

    def test_search_request_and_combined_results_are_limited_to_twenty(self):
        articles = [
            {
                "title": "Cannabis story {}".format(index),
                "url": "https://example.com/news/{}".format(index),
                "domain": "example.com",
                "seendate": "20261204T{:02d}0000Z".format(index % 24),
            }
            for index in range(MAX_NEWS_ITEMS + 5)
        ]
        with patch("scripts.fetch_news.request_json", return_value={"articles": articles}):
            results = collect_news()

        self.assertIn("maxrecords=20", build_request_url("cannabis"))
        self.assertEqual(len(results), MAX_NEWS_ITEMS)


class MadridScheduleTests(unittest.TestCase):
    def test_runs_at_eight_in_winter_and_summer(self):
        winter_utc = datetime(2026, 1, 15, 7, tzinfo=timezone.utc)
        summer_utc = datetime(2026, 7, 15, 6, tzinfo=timezone.utc)

        self.assertTrue(scheduled_run_is_due(winter_utc))
        self.assertTrue(scheduled_run_is_due(summer_utc))

    def test_skips_other_local_hours(self):
        not_eight_in_winter = datetime(2026, 1, 15, 6, tzinfo=timezone.utc)

        self.assertFalse(scheduled_run_is_due(not_eight_in_winter))


if __name__ == "__main__":
    unittest.main()
