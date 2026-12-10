import json
import unittest
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from scripts import fetch_news


NOW = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)


def pubmed_xml(records):
    return (
        "<PubmedArticleSet>{}</PubmedArticleSet>".format("".join(records))
    ).encode("utf-8")


def pubmed_record(pmid, title, year, month, day, doi="10.1234/paper"):
    return (
        "<PubmedArticle><MedlineCitation><PMID>{}</PMID><Article>"
        "<ArticleTitle>{}</ArticleTitle><Journal><Title>Research Journal</Title>"
        "<JournalIssue><PubDate><Year>{}</Year><Month>{}</Month><Day>{}</Day>"
        "</PubDate></JournalIssue></Journal><AuthorList><Author>"
        "<ForeName>Alex</ForeName><LastName>Smith</LastName></Author></AuthorList>"
        "</Article></MedlineCitation><PubmedData><ArticleIdList>"
        '<ArticleId IdType="doi">{}</ArticleId></ArticleIdList></PubmedData>'
        "</PubmedArticle>"
    ).format(pmid, title, year, month, day, doi)


class ArticleTests(unittest.TestCase):
    def test_normalizes_pubmed_metadata_and_generates_english_working_copy(self):
        article = fetch_news.normalize_article(
            "Cannabis and sleep",
            "12345",
            "10.1234/example",
            "Example Journal",
            "Alex Smith",
            "2026-12-01",
        )

        self.assertEqual(article["article_language"], "English")
        self.assertEqual(article["url"], "https://pubmed.ncbi.nlm.nih.gov/12345/")
        self.assertEqual(article["doi"], "10.1234/example")
        self.assertIn("verify its findings and limitations", article["draft_summary"])
        self.assertEqual(
            fetch_news.article_keys(article),
            {"pmid:12345", "doi:10.1234/example"},
        )

    def test_rejects_titles_without_a_cannabis_subject(self):
        article = fetch_news.normalize_article(
            "Coping flexibility in young adults",
            "12345",
            "",
            "Example Journal",
            "",
            "2026-12-01",
        )
        self.assertIsNone(article)

    def test_parses_pubmed_full_and_partial_dates(self):
        full_date_xml = b"""<Article><ArticleDate><Year>2026</Year><Month>Dec</Month><Day>8</Day></ArticleDate></Article>"""
        year_month_xml = b"""<Article><Journal><JournalIssue><PubDate><Year>2026</Year><Month>Nov</Month></PubDate></JournalIssue></Journal></Article>"""
        full_date = fetch_news.ElementTree.fromstring(full_date_xml)
        year_month = fetch_news.ElementTree.fromstring(year_month_xml)

        self.assertEqual(fetch_news.pubmed_publication_date(full_date), "2026-12-08")
        self.assertEqual(fetch_news.pubmed_publication_date(year_month), "2026-11-01")


class PubMedTests(unittest.TestCase):
    def test_searches_english_titles_and_requests_newest_publication_dates(self):
        xml = pubmed_xml([
            pubmed_record("100", "Cannabis research update", "2026", "12", "8"),
        ])
        with patch(
            "scripts.fetch_news.request_json",
            return_value={"esearchresult": {"idlist": ["100"]}},
        ) as search:
            with patch("scripts.fetch_news.request_url", return_value=xml):
                articles = fetch_news.fetch_pubmed(NOW)

        self.assertEqual(len(articles), 1)
        params = parse_qs(urlsplit(search.call_args.args[0]).query)
        self.assertEqual(params["sort"], ["pub_date"])
        self.assertEqual(params["retmax"], [str(fetch_news.PUBMED_RETMAX)])
        self.assertIn("[Title]", params["term"][0])
        self.assertIn("English[Language]", params["term"][0])

    def test_deduplicates_pubmed_records_that_share_a_doi(self):
        xml = pubmed_xml([
            pubmed_record("100", "Cannabis research update", "2026", "12", "8"),
            pubmed_record("101", "Cannabis research update", "2026", "12", "8"),
        ])
        with patch(
            "scripts.fetch_news.request_json",
            return_value={"esearchresult": {"idlist": ["100", "101"]}},
        ):
            with patch("scripts.fetch_news.request_url", return_value=xml):
                articles = fetch_news.fetch_pubmed(NOW)

        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0]["identifiers"]["pmid"], "100")

    def test_returns_no_records_when_pubmed_has_no_identifiers(self):
        with patch(
            "scripts.fetch_news.request_json",
            return_value={"esearchresult": {"idlist": []}},
        ):
            self.assertEqual(fetch_news.fetch_pubmed(NOW), [])


class SeenPaperTests(unittest.TestCase):
    def test_loads_ids_from_previous_legacy_items(self):
        previous = {
            "items": [{
                "doi": "10.1234/old",
                "identifiers": {"pmid": "456"},
            }]
        }
        with TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "news.json"
            path.write_text(json.dumps(previous), encoding="utf-8")

            seen = fetch_news.load_seen_ids(path)

        self.assertEqual(seen, {"pmid:456", "doi:10.1234/old"})

    def test_persists_seen_ids_between_runs(self):
        article = fetch_news.normalize_article(
            "Cannabis research",
            "789",
            "10.1234/new",
            "Research Journal",
            "",
            "2026-12-08",
        )
        with TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "news.json"
            fetch_news.write_news(
                [article],
                output_path=path,
                seen_ids={"pmid:456"},
                updated_at="2026-12-09T10:00:00Z",
            )

            seen = fetch_news.load_seen_ids(path)

        self.assertEqual(
            seen,
            {"pmid:456", "pmid:789", "doi:10.1234/new"},
        )

    def test_surfaces_corrupt_saved_state_instead_of_resetting_deduplication(self):
        with TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "news.json"
            path.write_text("{", encoding="utf-8")

            with self.assertRaisesRegex(RuntimeError, "Could not read the previous"):
                fetch_news.load_seen_ids(path)


class CollectNewsTests(unittest.TestCase):
    def test_returns_at_most_ten_newest_unseen_papers(self):
        papers = [
            fetch_news.normalize_article(
                "Cannabis study {}".format(index),
                str(100 + index),
                "10.1234/{}".format(index),
                "",
                "",
                (NOW - timedelta(days=15 - index)).date().isoformat(),
            )
            for index in range(1, 16)
        ]
        with patch("scripts.fetch_news.fetch_pubmed", return_value=papers):
            with patch("scripts.fetch_news.fetch_commons_images", return_value=[]):
                results = fetch_news.collect_news(
                    now=NOW,
                    seen_ids={"pmid:115", "doi:10.1234/15"},
                )

        self.assertEqual(len(results), fetch_news.MAX_NEWS_ITEMS)
        self.assertEqual(results[0]["identifiers"]["pmid"], "114")
        self.assertEqual(results[-1]["identifiers"]["pmid"], "105")
        self.assertTrue(all(item["image"] is None for item in results))

    def test_excludes_seen_doi_and_duplicate_pmids(self):
        paper = fetch_news.normalize_article(
            "Cannabis research",
            "123",
            "10.1234/repeat",
            "",
            "",
            "2026-12-08",
        )
        with patch("scripts.fetch_news.fetch_pubmed", return_value=[paper]):
            with patch("scripts.fetch_news.fetch_commons_images", return_value=[]):
                results = fetch_news.collect_news(
                    now=NOW,
                    seen_ids={"doi:10.1234/repeat"},
                )

        self.assertEqual(results, [])

    def test_rejects_naive_run_times(self):
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            fetch_news.collect_news(now=datetime(2026, 12, 9, 10), seen_ids=set())


class OutputAndScheduleTests(unittest.TestCase):
    def test_writes_pubmed_metadata_and_daily_cap(self):
        with TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "news.json"
            fetch_news.write_news(
                [],
                output_path=path,
                updated_at="2026-12-09T10:00:00Z",
                seen_ids={"pmid:123"},
            )
            document = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(document["provider"], "PubMed / NCBI E-utilities")
        self.assertEqual(document["provider_sources"], [fetch_news.PUBMED_API])
        self.assertEqual(document["max_new_items_per_run"], 10)
        self.assertEqual(document["seen_ids"], ["pmid:123"])
        self.assertEqual(document["items"], [])

    def test_accumulates_articles_across_runs_without_duplicate_ids(self):
        older = fetch_news.normalize_article(
            "Cannabis research old",
            "123",
            "10.1234/old",
            "Research Journal",
            "",
            "2026-12-07",
        )
        newer = fetch_news.normalize_article(
            "Cannabis research new",
            "456",
            "10.1234/new",
            "Research Journal",
            "",
            "2026-12-08",
        )
        duplicate = dict(older, title="Duplicate copy")
        with TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "news.json"
            fetch_news.write_news([older], output_path=path)
            fetch_news.write_news([newer, duplicate], output_path=path)
            document = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(
            [item["identifiers"]["pmid"] for item in document["items"]],
            ["456", "123"],
        )

    def test_runs_at_eight_in_winter_and_summer(self):
        self.assertTrue(
            fetch_news.scheduled_run_is_due(datetime(2026, 1, 15, 7, tzinfo=timezone.utc))
        )
        self.assertTrue(
            fetch_news.scheduled_run_is_due(datetime(2026, 7, 15, 6, tzinfo=timezone.utc))
        )
        self.assertFalse(
            fetch_news.scheduled_run_is_due(datetime(2026, 1, 15, 6, tzinfo=timezone.utc))
        )

    def test_surfaces_http_errors_with_url_and_status(self):
        error = HTTPError(
            "https://example.org/api",
            429,
            "Too Many Requests",
            {},
            BytesIO(b"rate limited"),
        )
        with patch("scripts.fetch_news.urlopen", side_effect=error):
            with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
                fetch_news.request_url("https://example.org/api")

    def test_extracts_wikimedia_commons_license_and_attribution(self):
        data = {
            "query": {
                "pages": {
                    "1": {
                        "title": "File:Cannabis.jpg",
                        "imageinfo": [{
                            "thumburl": "https://upload.wikimedia.org/image.jpg",
                            "descriptionurl": "https://commons.wikimedia.org/wiki/File:Cannabis.jpg",
                            "extmetadata": {
                                "ObjectName": {"value": "Cannabis plant"},
                                "ImageDescription": {"value": "Cannabis plant"},
                                "Artist": {"value": "<a href='/wiki/User:Alex'>Alex</a>"},
                                "LicenseShortName": {"value": "CC BY 4.0"},
                                "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0/"},
                            },
                        }],
                    }
                }
            }
        }
        with patch("scripts.fetch_news.request_json", return_value=data):
            [image] = fetch_news.fetch_commons_images(1)

        self.assertEqual(image["credit"], "Alex")
        self.assertEqual(image["license"], "CC BY 4.0")
        self.assertEqual(image["alt"], "Cannabis plant")


if __name__ == "__main__":
    unittest.main()
