import argparse
from datetime import date, datetime, timedelta, timezone
import html
import json
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zoneinfo import ZoneInfo


OUTPUT_PATH = Path(__file__).resolve().parents[1] / "data" / "news.json"
MAX_NEWS_ITEMS = 10
PUBMED_RETMAX = 200
SEARCH_WINDOW_DAYS = 90
USER_AGENT = "CannabisPapersResearchNews/1.0 (academic literature discovery)"
PUBMED_API = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
PUBMED_SEARCH_URL = PUBMED_API + "esearch.fcgi"
PUBMED_FETCH_URL = PUBMED_API + "efetch.fcgi"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
CANNABIS_TITLE_PATTERN = re.compile(
    r"\b(?:cannabis|marijuana|marihuana|hemp|cannabinoids?|cannabidiol|"
    r"cbd|thc|tetrahydrocannabinol)\b",
    re.IGNORECASE,
)


def request_url(url, headers=None, timeout=30):
    request_headers = {
        "Accept": "application/json, application/xml, text/xml",
        "User-Agent": USER_AGENT,
    }
    request_headers.update(headers or {})
    request = Request(url, headers=request_headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.read()
    except HTTPError as error:
        raise RuntimeError(
            "API request {} returned HTTP {}: {}".format(url, error.code, error.reason)
        ) from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError("Could not retrieve API response {}: {}".format(url, error)) from error


def request_json(url, headers=None):
    try:
        return json.loads(request_url(url, headers=headers).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError("API returned invalid JSON for {}: {}".format(url, error)) from error


def utc_iso(value):
    if not value:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        raw = str(value).strip()
        if not raw:
            return None
        if re.fullmatch(r"\d{4}", raw):
            raw += "-01-01"
        elif re.fullmatch(r"\d{4}-\d{2}", raw):
            raw += "-01"
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed = datetime.combine(date.fromisoformat(raw[:10]), datetime.min.time())
            except ValueError:
                return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def is_recent(published_at, cutoff, now):
    normalized = utc_iso(published_at)
    if not normalized:
        return False
    published = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    return cutoff <= published <= now


def format_date(value):
    return value.strftime("%Y-%m-%d")


def is_cannabis_paper(title):
    return bool(CANNABIS_TITLE_PATTERN.search(str(title or "")))


def make_draft_summary(title, journal, published_at):
    published_date = utc_iso(published_at)
    date_text = published_date[:10] if published_date else "recently"
    publication = " in {}".format(journal) if journal else ""
    return (
        "A research paper titled “{}” was published{} on {}. "
        "Read the linked paper to verify its findings and limitations before writing a news report."
    ).format(title, publication, date_text)


def normalize_article(title, pmid, doi, journal, authors, published_at):
    title = re.sub(r"\s+", " ", str(title or "")).strip()
    published_at = utc_iso(published_at)
    pmid = str(pmid or "").strip()
    if not title or not pmid or not published_at or not is_cannabis_paper(title):
        return None
    article = {
        "title": title,
        "url": "https://pubmed.ncbi.nlm.nih.gov/{}/".format(pmid),
        "source": "PubMed",
        "published_at": published_at,
        "article_language": "English",
        "journal": str(journal or "").strip(),
        "authors": str(authors or "").strip(),
        "doi": str(doi or "").strip().lower().removeprefix("https://doi.org/"),
        "identifiers": {"pmid": pmid},
    }
    article["draft_summary"] = make_draft_summary(
        title, article["journal"], published_at
    )
    return article


def article_keys(article):
    identifiers = article.get("identifiers") or {}
    keys = set()
    pmid = identifiers.get("pmid")
    doi = article.get("doi")
    if pmid:
        keys.add("pmid:{}".format(str(pmid).casefold()))
    if doi:
        normalized_doi = str(doi).strip().lower().removeprefix("https://doi.org/")
        if normalized_doi:
            keys.add("doi:{}".format(normalized_doi))
    return keys


def load_news_document(output_path=OUTPUT_PATH):
    if not output_path.exists():
        return {}
    try:
        document = json.loads(output_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(
            "Could not read the previous research index {}: {}".format(output_path, error)
        ) from error
    if not isinstance(document, dict):
        raise ValueError("The previous research index must be a JSON object")
    return document


def load_seen_ids(output_path=OUTPUT_PATH):
    document = load_news_document(output_path)
    saved_ids = document.get("seen_ids", [])
    previous_items = document.get("items", [])
    if not isinstance(saved_ids, list) or not isinstance(previous_items, list):
        raise ValueError("The previous research index has invalid items or seen_ids")
    seen = {
        str(value).strip().casefold()
        for value in saved_ids
        if str(value).strip()
    }
    for article in previous_items:
        if isinstance(article, dict):
            seen.update(article_keys(article))
    return seen


def _query_url(base, params):
    return "{}?{}".format(base, urlencode(params))


def pubmed_publication_date(article_data):
    article_date = article_data.find("./ArticleDate")
    date_node = article_date if article_date is not None else article_data.find(
        "./Journal/JournalIssue/PubDate"
    )
    if date_node is None:
        return None

    year = date_node.findtext("./Year")
    month = date_node.findtext("./Month")
    day = date_node.findtext("./Day")
    if not year:
        year = date_node.findtext("./MedlineDate")
    if not year:
        return None
    year_match = re.search(r"\b\d{4}\b", year)
    if not year_match:
        return None
    year = year_match.group(0)

    month_number = None
    if month:
        if month.isdigit():
            month_number = int(month)
        else:
            try:
                month_number = datetime.strptime(month[:3], "%b").month
            except ValueError:
                pass
    if month_number and 1 <= month_number <= 12:
        month_text = "{:02d}".format(month_number)
        day_text = "{:02d}".format(int(day)) if day and day.isdigit() else "01"
        return "{}-{}-{}".format(year, month_text, day_text)
    return year


def fetch_pubmed(now):
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    cutoff = now - timedelta(days=SEARCH_WINDOW_DAYS)
    term = (
        "(cannabis[Title] OR marijuana[Title] OR marihuana[Title] OR hemp[Title] "
        "OR cannabinoid[Title] OR cannabidiol[Title] OR THC[Title] "
        "OR tetrahydrocannabinol[Title]) AND English[Language] "
        'AND ("{}"[Date - Publication] : "{}"[Date - Publication])'
    ).format(format_date(cutoff), format_date(now))
    search_url = _query_url(
        PUBMED_SEARCH_URL,
        {
            "db": "pubmed",
            "term": term,
            "retmode": "json",
            "retmax": PUBMED_RETMAX,
            "sort": "pub_date",
        },
    )
    result = request_json(search_url).get("esearchresult", {})
    ids = result.get("idlist", [])
    if not ids:
        return []

    xml_url = _query_url(
        PUBMED_FETCH_URL,
        {"db": "pubmed", "id": ",".join(ids), "retmode": "xml"},
    )
    try:
        root = ElementTree.fromstring(request_url(xml_url))
    except ElementTree.ParseError as error:
        raise RuntimeError("PubMed returned invalid XML: {}".format(error)) from error

    articles = []
    seen_in_response = set()
    for record in root.findall(".//PubmedArticle"):
        citation = record.find("./MedlineCitation")
        article_data = citation.find("./Article") if citation is not None else None
        if article_data is None or citation is None:
            continue
        pmid = citation.findtext("./PMID")
        title_element = article_data.find("./ArticleTitle")
        title = "".join(title_element.itertext()) if title_element is not None else ""
        doi = ""
        for article_id in record.findall(".//PubmedData/ArticleIdList/ArticleId"):
            if article_id.get("IdType") == "doi":
                doi = article_id.text or ""
                break
        journal = article_data.findtext("./Journal/Title") or ""
        authors = "; ".join(
            " ".join(
                filter(
                    None,
                    (
                        author.findtext("./ForeName"),
                        author.findtext("./LastName"),
                    ),
                )
            )
            for author in article_data.findall("./AuthorList/Author")
        )
        article = normalize_article(
            title,
            pmid,
            doi,
            journal,
            authors,
            pubmed_publication_date(article_data),
        )
        if not article or not is_recent(article["published_at"], cutoff, now):
            continue
        keys = article_keys(article)
        if keys & seen_in_response:
            continue
        seen_in_response.update(keys)
        articles.append(article)
    return articles


def clean_metadata(value):
    return html.unescape(re.sub(r"<[^>]*>", "", str(value or ""))).strip()


def fetch_commons_images(limit):
    if limit <= 0:
        return []
    url = _query_url(
        COMMONS_API,
        {
            "action": "query",
            "generator": "search",
            "gsrsearch": "cannabis sativa plant",
            "gsrnamespace": 6,
            "gsrlimit": min(limit * 2, 50),
            "prop": "imageinfo",
            "iiprop": "url|extmetadata",
            "iiurlwidth": 960,
            "format": "json",
        },
    )
    data = request_json(url, headers={"Accept": "application/json"})
    pages = data.get("query", {}).get("pages", {})
    images = []
    for page in pages.values():
        image_info = (page.get("imageinfo") or [{}])[0]
        metadata = image_info.get("extmetadata") or {}
        license_name = clean_metadata(
            (metadata.get("LicenseShortName") or {}).get("value")
        )
        page_title = page.get("title", "")
        object_name = clean_metadata((metadata.get("ObjectName") or {}).get("value"))
        description = clean_metadata((metadata.get("ImageDescription") or {}).get("value"))
        searchable_text = " ".join((page_title, object_name, description)).casefold()
        if (
            not license_name
            or not re.search(r"cannabis|marijuana|hemp|cannabinoid", searchable_text)
        ):
            continue
        artist = clean_metadata((metadata.get("Artist") or {}).get("value"))
        image_url = image_info.get("thumburl") or image_info.get("url")
        page_url = image_info.get("descriptionurl")
        if not image_url or not page_url:
            continue
        license_url = (metadata.get("LicenseUrl") or {}).get("value", "")
        if license_url.startswith("http://"):
            license_url = "https://" + license_url[len("http://"):]
        images.append({
            "url": image_url,
            "page_url": page_url,
            "alt": object_name or page_title or "Cannabis research illustration",
            "credit": artist or "Wikimedia Commons contributor",
            "license": license_name,
            "license_url": license_url,
        })
        if len(images) >= limit:
            break
    return images


def collect_news(now=None, seen_ids=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    cutoff = now - timedelta(days=SEARCH_WINDOW_DAYS)
    known_ids = load_seen_ids() if seen_ids is None else set(seen_ids)

    articles = fetch_pubmed(now)
    new_articles = []
    batch_ids = set()
    for article in articles:
        if not is_recent(article["published_at"], cutoff, now):
            continue
        keys = article_keys(article)
        if not keys or keys & known_ids or keys & batch_ids:
            continue
        batch_ids.update(keys)
        new_articles.append(article)

    new_articles.sort(
        key=lambda article: (article["published_at"], article["title"].casefold()),
        reverse=True,
    )
    selected = new_articles[:MAX_NEWS_ITEMS]
    for article in selected:
        article["image"] = None
    try:
        for article, image in zip(selected, fetch_commons_images(len(selected))):
            article["image"] = image
    except (RuntimeError, ValueError, KeyError, TypeError, IndexError) as error:
        print(
            "Warning: Wikimedia Commons images could not be retrieved: {}".format(error),
            file=sys.stderr,
        )
    return selected


def scheduled_run_is_due(now):
    madrid_time = now.astimezone(ZoneInfo("Europe/Madrid"))
    return madrid_time.hour == 8


def merge_news_items(existing_items, new_items):
    merged = []
    seen_keys = set()
    for article in list(existing_items) + list(new_items):
        if not isinstance(article, dict):
            continue
        keys = article_keys(article)
        if not keys and article.get("url"):
            keys = {"url:{}".format(str(article["url"]).strip().casefold())}
        if keys and keys & seen_keys:
            continue
        merged.append(article)
        seen_keys.update(keys)
    merged.sort(
        key=lambda article: (
            str(article.get("published_at") or ""),
            str(article.get("title") or "").casefold(),
        ),
        reverse=True,
    )
    return merged


def write_news(items, output_path=OUTPUT_PATH, updated_at=None, seen_ids=None):
    previous_document = load_news_document(output_path)
    previous_items = previous_document.get("items", [])
    previous_ids = previous_document.get("seen_ids", [])
    if not isinstance(previous_items, list) or not isinstance(previous_ids, list):
        raise ValueError("The previous research index has invalid items or seen_ids")

    all_seen_ids = {
        str(value).strip().casefold()
        for value in previous_ids
        if str(value).strip()
    }
    if seen_ids is not None:
        all_seen_ids.update(seen_ids)
    all_items = merge_news_items(previous_items, items)
    for article in all_items:
        all_seen_ids.update(article_keys(article))
    document = {
        "provider": "PubMed / NCBI E-utilities",
        "provider_sources": [PUBMED_API],
        "image_provider": "Wikimedia Commons",
        "updated_at": updated_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "search_window_days": SEARCH_WINDOW_DAYS,
        "max_new_items_per_run": MAX_NEWS_ITEMS,
        "seen_ids": sorted(all_seen_ids),
        "items": all_items,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_suffix(output_path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(output_path)


def main():
    parser = argparse.ArgumentParser(
        description="Discover up to ten new English-language cannabis papers from PubMed."
    )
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

    seen_ids = load_seen_ids()
    items = collect_news(now=now, seen_ids=seen_ids)
    write_news(
        items,
        updated_at=now.isoformat().replace("+00:00", "Z"),
        seen_ids=seen_ids,
    )
    print("Saved {} new research papers to {}.".format(len(items), OUTPUT_PATH))


if __name__ == "__main__":
    main()
