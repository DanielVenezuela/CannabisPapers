import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


API_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
PROJECT_URL = "https://www.gdeltproject.org/"
OUTPUT_PATH = Path(__file__).resolve().parents[1] / "data" / "news.json"
MAX_NEWS_ITEMS = 20
SEARCHES = (
    ("en", "(cannabis OR marijuana OR weed OR hemp) sourcelang:english"),
    ("es", "(cannabis OR marihuana OR cáñamo) sourcelang:spanish"),
)


def parse_published_at(value):
    if not value:
        return None
    published = datetime.strptime(value, "%Y%m%dT%H%M%SZ")
    return published.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def parse_articles(payload, search_language):
    articles = payload.get("articles")
    if not isinstance(articles, list):
        raise ValueError("GDELT response does not contain an articles list")

    parsed = []
    for article in articles:
        if not isinstance(article, dict):
            continue
        title = article.get("title", "").strip()
        url = article.get("url", "").strip()
        parts = urlsplit(url)
        if not title or parts.scheme != "https" or not parts.netloc:
            continue

        domain = article.get("domain", "").strip() or parts.netloc
        parsed.append({
            "title": title,
            "url": url,
            "source": domain,
            "published_at": parse_published_at(article.get("seendate")),
            "search_language": search_language,
            "article_language": article.get("language", ""),
        })
    return parsed


def build_request_url(query):
    params = urlencode({
        "query": query,
        "mode": "ArtList",
        "format": "json",
        "maxrecords": MAX_NEWS_ITEMS,
        "timespan": "24h",
        "sort": "datedesc",
    })
    return "{}?{}".format(API_URL, params)


def request_json(url):
    request = Request(url, headers={"User-Agent": "CannabisPapersNewsReader/1.0"})
    try:
        with urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        retry_after = error.headers.get("Retry-After") if error.headers else None
        retry_note = " Retry-After: {}.".format(retry_after) if retry_after else ""
        raise RuntimeError(
            "GDELT returned HTTP {}: {}.{}".format(error.code, error.reason, retry_note)
        ) from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError("Could not retrieve GDELT news: {}".format(error)) from error
    except json.JSONDecodeError as error:
        raise RuntimeError("GDELT returned invalid JSON: {}".format(error)) from error


def collect_news():
    by_url = {}
    for language, query in SEARCHES:
        payload = request_json(build_request_url(query))
        for article in parse_articles(payload, language):
            existing = by_url.get(article["url"])
            if existing is None:
                by_url[article["url"]] = article
            elif language not in existing["search_language"].split(","):
                existing["search_language"] += "," + language

    sorted_articles = sorted(
        by_url.values(),
        key=lambda article: article["published_at"] or "",
        reverse=True,
    )
    return sorted_articles[:MAX_NEWS_ITEMS]


def scheduled_run_is_due(now):
    madrid_time = now.astimezone(ZoneInfo("Europe/Madrid"))
    return madrid_time.hour == 8


def write_news(items, output_path=OUTPUT_PATH, updated_at=None):
    document = {
        "provider": "GDELT",
        "provider_url": PROJECT_URL,
        "updated_at": updated_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "search_window_hours": 24,
        "items": items,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_suffix(output_path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(output_path)


def main():
    parser = argparse.ArgumentParser(description="Fetch cannabis news metadata from GDELT.")
    parser.add_argument(
        "--scheduled",
        action="store_true",
        help="Run only when the current local time in Madrid is 08:00.",
    )
    args = parser.parse_args()

    now = datetime.now(timezone.utc)
    if args.scheduled and not scheduled_run_is_due(now):
        print("Skipping this UTC schedule; it is not 08:00 in Europe/Madrid.")
        return

    items = collect_news()
    write_news(items, updated_at=now.isoformat().replace("+00:00", "Z"))
    print("Saved {} news items to {}.".format(len(items), OUTPUT_PATH))


if __name__ == "__main__":
    main()
