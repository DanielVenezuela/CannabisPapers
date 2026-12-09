import json
import unittest
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from scripts import fetch_news


NOW = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)


class NormalizeArticleTests(unittest.TestCase):
    def test_builds_an_english_editorial_draft_without_copying_an_abstract(self):
        article = fetch_news.normalize_article(
            "Cannabis and sleep",
            "https://example.org/paper",
            "Example Journal",
            "2026-12-01",
            journal="Example Journal",
        )

        self.assertEqual(article["article_language"], "English")
        self.assertIn("verify its findings and limitations", article["draft_summary"])
        self.assertNotIn("abstract", article)
        self.assertEqual(article["published_at"], "2026-12-01T00:00:00Z")

    def test_deduplicates_by_doi_and_combines_provider_metadata(self):
        first = fetch_news.normalize_article(
            "Cannabis paper",
            "https://example.org/one",
            "PubMed",
            "2026-12-01",
            doi="https://doi.org/10.1234/Example",
            identifiers={"pmid": "123"},
        )
        second = fetch_news.normalize_article(
            "Cannabis paper",
            "https://doi.org/10.1234/example",
            "OpenAlex",
            "2026-12-01",
            doi="10.1234/example",
            identifiers={"openalex": "W123"},
            citation_count=12,
        )

        [merged] = fetch_news.merge_articles([first, second])

        self.assertEqual(merged["sources"], ["OpenAlex", "PubMed"])
        self.assertEqual(merged["citation_count"], 12)
        self.assertEqual(merged["importance_score"], 32)
        self.assertEqual(merged["identifiers"], {"pmid": "123", "openalex": "W123"})

    def test_rejects_items_without_a_valid_https_source_or_date(self):
        self.assertIsNone(
            fetch_news.normalize_article(
                "Cannabis paper", "javascript:alert(1)", "Example", "2026-12-01"
            )
        )
        self.assertIsNone(
            fetch_news.normalize_article(
                "Cannabis paper", "https://example.org", "Example", "unknown"
            )
        )


class PubMedTests(unittest.TestCase):
    def test_parses_pmid_doi_authors_journal_and_date(self):
        search_result = {"esearchresult": {"idlist": ["12345"]}}
        response = b"""<PubmedArticleSet><PubmedArticle>
          <MedlineCitation><PMID>12345</PMID><Article>
            <ArticleTitle>Cannabis research</ArticleTitle>
            <Journal><Title>Research Journal</Title><JournalIssue>
              <PubDate><Year>2026</Year><Month>12</Month><Day>1</Day></PubDate>
            </JournalIssue></Journal>
            <AuthorList><Author><ForeName>Alex</ForeName><LastName>Smith</LastName></Author></AuthorList>
          </Article></MedlineCitation>
          <PubmedData><ArticleIdList><ArticleId IdType="doi">10.1234/paper</ArticleId></ArticleIdList></PubmedData>
        </PubmedArticle></PubmedArticleSet>"""
        with patch("scripts.fetch_news.request_json", return_value=search_result):
            with patch("scripts.fetch_news.request_url", return_value=response):
                [article] = fetch_news.fetch_pubmed(NOW)

        self.assertEqual(article["identifiers"], {"pmid": "12345"})
        self.assertEqual(article["doi"], "10.1234/paper")
        self.assertEqual(article["journal"], "Research Journal")
        self.assertEqual(article["authors"], "Alex Smith")


class ProviderParsingTests(unittest.TestCase):
    def test_filters_known_non_english_records(self):
        self.assertTrue(fetch_news.is_english_record({"title": "Cannabis and sleep"}))
        self.assertFalse(
            fetch_news.is_english_record({"title": "Efectos del cannabis en adultos"})
        )
        self.assertFalse(
            fetch_news.is_english_record({"title": "Cannabis study", "language": "pt"})
        )
        self.assertTrue(fetch_news.is_cannabis_paper("Cannabinoid effects in adults"))
        self.assertFalse(fetch_news.is_cannabis_paper("Coping flexibility in young adults"))

    def test_parses_arxiv_atom_results(self):
        response = b"""<feed xmlns="http://www.w3.org/2005/Atom">
          <entry><id>https://arxiv.org/abs/2612.01234</id>
          <title> Cannabis research advances </title>
          <published>2026-12-08T11:00:00Z</published>
          <author><name>Alex Smith</name></author></entry>
        </feed>"""
        with patch("scripts.fetch_news.request_url", return_value=response):
            [article] = fetch_news.fetch_arxiv(NOW)

        self.assertEqual(article["title"], "Cannabis research advances")
        self.assertEqual(article["identifiers"]["arxiv"], "2612.01234")
        self.assertEqual(article["authors"], "Alex Smith")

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


class CollectNewsTests(unittest.TestCase):
    def test_ranks_recent_deduplicated_papers_and_attaches_images(self):
        first = fetch_news.normalize_article(
            "Recent cannabis paper", "https://example.org/one", "PubMed", "2026-12-08",
            doi="10.1234/recent",
        )
        duplicate = fetch_news.normalize_article(
            "Recent cannabis paper", "https://example.org/two", "OpenAlex", "2026-12-08",
            doi="10.1234/recent",
        )
        older = fetch_news.normalize_article(
            "Older cannabis paper", "https://example.org/older", "arXiv", "2026-10-01",
            identifiers={"arxiv": "2610.12345"},
            citation_count=50,
        )
        providers = (
            ("PubMed", lambda _now: [
                first,
                older,
                fetch_news.normalize_article(
                    "Coping flexibility in young adults",
                    "https://example.org/unrelated",
                    "PubMed",
                    "2026-12-08",
                ),
            ]),
            ("OpenAlex", lambda _now: [duplicate]),
        )
        with patch.object(fetch_news, "PROVIDERS", providers):
            with patch.object(fetch_news, "fetch_commons_images", return_value=[]):
                results = fetch_news.collect_news(now=NOW)

        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["title"], "Older cannabis paper")
        self.assertEqual(results[1]["sources"], ["OpenAlex", "PubMed"])
        self.assertIn("image", results[0])

    def test_continues_after_one_provider_fails_but_raises_if_all_fail(self):
        providers = (
            ("Unavailable", lambda _now: (_ for _ in ()).throw(RuntimeError("offline"))),
            ("Available", lambda _now: []),
        )
        with patch.object(fetch_news, "PROVIDERS", providers):
            with patch("sys.stderr"):
                self.assertEqual(fetch_news.collect_news(now=NOW), [])

        failing_providers = tuple(
            (name, lambda _now: (_ for _ in ()).throw(RuntimeError("offline")))
            for name in ("One", "Two")
        )
        with patch.object(fetch_news, "PROVIDERS", failing_providers):
            with self.assertRaisesRegex(RuntimeError, "any provider"):
                fetch_news.collect_news(now=NOW)

    def test_rejects_naive_run_times(self):
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            fetch_news.collect_news(now=datetime(2026, 12, 9, 10))


class OutputAndScheduleTests(unittest.TestCase):
    def test_writes_academic_provider_metadata_and_items(self):
        with self.subTest("metadata"):
            from tempfile import TemporaryDirectory

            with TemporaryDirectory() as temporary_directory:
                output_path = Path(temporary_directory) / "news.json"
                fetch_news.write_news(
                    [{"title": "Paper"}],
                    output_path=output_path,
                    updated_at="2026-12-09T10:00:00Z",
                )
                document = json.loads(output_path.read_text(encoding="utf-8"))

        self.assertEqual(document["provider"], "Academic research APIs")
        self.assertEqual(document["image_provider"], "Wikimedia Commons")
        self.assertEqual(document["items"], [{"title": "Paper"}])
        self.assertEqual(document["search_window_days"], 90)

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


if __name__ == "__main__":
    unittest.main()
