import argparse
from datetime import date, datetime, timedelta, timezone
import html
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zoneinfo import ZoneInfo


OUTPUT_PATH = Path(__file__).resolve().parents[1] / "data" / "news.json"
MAX_NEWS_ITEMS = 20
MAX_RESULTS_PER_SOURCE = 50
SEARCH_WINDOW_DAYS = 90
USER_AGENT = "CannabisPapersResearchNews/1.0 (academic literature discovery)"
API_SOURCES = (
    "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/",
    "https://www.ebi.ac.uk/europepmc/webservices/rest/",
    "https://api.openalex.org/works",
    "https://api.semanticscholar.org/graph/v1/paper/search",
    "https://api.core.ac.uk/v3/search/works/",
    "https://export.arxiv.org/api/query",
    "https://commons.wikimedia.org/w/api.php",
)


def request_url(url, headers=None, timeout=30):
    request_headers = {
        "Accept": "application/json, application/atom+xml, application/xml, text/xml",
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


def make_draft_summary(title, journal, published_at):
    published_date = utc_iso(published_at)
    date_text = published_date[:10] if published_date else "recently"
    publication = " in {}".format(journal) if journal else ""
    return (
        "A research paper titled “{}” was published{} on {}. "
        "Read the linked paper to verify its findings and limitations before writing a news report."
    ).format(title, publication, date_text)


def normalize_article(
    title,
    url,
    source,
    published_at,
    doi=None,
    identifiers=None,
    journal="",
    authors="",
    citation_count=0,
):
    title = re.sub(r"\s+", " ", str(title or "")).strip()
    published_at = utc_iso(published_at)
    parts = urlsplit(str(url or "").strip())
    if not title or not published_at or parts.scheme != "https" or not parts.netloc:
        return None
    try:
        count = max(0, int(citation_count or 0))
    except (TypeError, ValueError):
        count = 0

    identifiers = identifiers or {}
    article = {
        "title": title,
        "url": url,
        "source": source,
        "sources": [source],
        "published_at": published_at,
        "article_language": "English",
        "journal": str(journal or "").strip(),
        "authors": str(authors or "").strip(),
        "doi": str(doi or "").strip().lower().removeprefix("https://doi.org/"),
        "identifiers": identifiers,
        "citation_count": count,
    }
    article["draft_summary"] = make_draft_summary(
        title, article["journal"], published_at
    )
    return article


NON_ENGLISH_TITLE_MARKERS = {
    "das", "de", "del", "des", "dos", "du", "el", "en", "et", "la", "las",
    "les", "los", "mais", "para", "por", "que", "una", "uno", "und", "une",
    "unos", "unas", "con", "sobre", "estudio", "efectos", "em", "uma",
}
CANNABIS_TITLE_PATTERN = re.compile(
    r"\b(?:cannabis|marijuana|marihuana|hemp|cannabinoids?|cannabidiol|"
    r"cbd|thc|tetrahydrocannabinol)\b",
    re.IGNORECASE,
)


def is_english_record(record):
    language = record.get("language")
    if isinstance(language, dict):
        language = language.get("code") or language.get("name")
    if language:
        return str(language).casefold() in {"en", "eng", "english"}
    title_words = set(re.findall(r"[a-z]+", str(record.get("title") or "").casefold()))
    return len(title_words & NON_ENGLISH_TITLE_MARKERS) < 2


def is_cannabis_paper(title):
    return bool(CANNABIS_TITLE_PATTERN.search(str(title or "")))


def article_key(article):
    if article["doi"]:
        return "doi:" + article["doi"]
    for identifier in ("pmid", "arxiv", "openalex", "semantic_scholar", "core"):
        value = article["identifiers"].get(identifier)
        if value:
            return "{}:{}".format(identifier, str(value).casefold())
    return article["url"].rstrip("/").casefold()


def merge_articles(articles):
    merged = {}
    for article in articles:
        key = article_key(article)
        existing = merged.get(key)
        if existing is None:
            merged[key] = article
            continue
        existing["sources"] = sorted(set(existing["sources"] + article["sources"]))
        existing["citation_count"] = max(
            existing["citation_count"], article["citation_count"]
        )
        for name, value in article["identifiers"].items():
            if value and not existing["identifiers"].get(name):
                existing["identifiers"][name] = value
        if not existing["journal"] and article["journal"]:
            existing["journal"] = article["journal"]
        if not existing["authors"] and article["authors"]:
            existing["authors"] = article["authors"]
        if not existing["doi"] and article["doi"]:
            existing["doi"] = article["doi"]
        existing["source"] = "; ".join(existing["sources"])
        existing["draft_summary"] = make_draft_summary(
            existing["title"], existing["journal"], existing["published_at"]
        )
    for article in merged.values():
        article["importance_score"] = (
            article["citation_count"] + 10 * len(article["sources"])
        )
    return list(merged.values())


def _query_url(base, params):
    return "{}?{}".format(base, urlencode(params))


def fetch_pubmed(now):
    cutoff = now - timedelta(days=SEARCH_WINDOW_DAYS)
    search_url = _query_url(
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
        {
            "db": "pubmed",
            "term": (
                '(cannabis[Title/Abstract] OR marijuana[Title/Abstract] OR '
                'hemp[Title/Abstract]) AND English[Language] AND '
                '("{}"[Date - Publication] : "{}"[Date - Publication])'
            ).format(format_date(cutoff), format_date(now)),
            "retmode": "json",
            "retmax": MAX_RESULTS_PER_SOURCE,
            "sort": "date",
        },
    )
    result = request_json(search_url).get("esearchresult", {})
    ids = result.get("idlist", [])
    if not ids:
        return []

    xml_url = _query_url(
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi",
        {"db": "pubmed", "id": ",".join(ids), "retmode": "xml"},
    )
    try:
        root = ElementTree.fromstring(request_url(xml_url))
    except ElementTree.ParseError as error:
        raise RuntimeError("PubMed returned invalid XML: {}".format(error)) from error

    articles = []
    for record in root.findall(".//PubmedArticle"):
        citation = record.find("./MedlineCitation")
        article_data = citation.find("./Article") if citation is not None else None
        if article_data is None:
            continue
        pmid = citation.findtext("./PMID") if citation is not None else None
        title_element = article_data.find("./ArticleTitle")
        title = "".join(title_element.itertext()) if title_element is not None else ""
        pub_date = article_data.find("./Journal/JournalIssue/PubDate")
        date_text = ""
        if pub_date is not None:
            date_text = pub_date.findtext("./Year") or pub_date.findtext("./MedlineDate") or ""
            month = pub_date.findtext("./Month")
            day = pub_date.findtext("./Day")
            month_number = None
            if month:
                if month.isdigit():
                    month_number = int(month)
                else:
                    try:
                        month_number = datetime.strptime(month[:3], "%b").month
                    except ValueError:
                        pass
            if date_text[:4].isdigit() and month_number:
                date_text = "{}-{:02d}".format(date_text[:4], month_number)
                if day and day.isdigit():
                    date_text += "-{:02d}".format(int(day))
        article_dates = article_data.find("./ArticleDate/Year")
        if article_dates is not None:
            month = article_data.findtext("./ArticleDate/Month") or "01"
            day = article_data.findtext("./ArticleDate/Day") or "01"
            date_text = "{}-{}-{}".format(article_dates.text, month, day)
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
        normalized = normalize_article(
            title,
            "https://pubmed.ncbi.nlm.nih.gov/{}/".format(pmid),
            "PubMed",
            date_text,
            doi=doi,
            identifiers={"pmid": pmid},
            journal=journal,
            authors=authors,
        )
        if normalized and is_recent(normalized["published_at"], cutoff, now):
            articles.append(normalized)
    return articles


def fetch_europe_pmc(now):
    cutoff = now - timedelta(days=SEARCH_WINDOW_DAYS)
    query = (
        "(TITLE_ABS:cannabis OR TITLE_ABS:marijuana OR TITLE_ABS:hemp) "
        "AND LANG:eng AND FIRST_PDATE:[{} TO {}]"
    ).format(format_date(cutoff), format_date(now))
    url = _query_url(
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        {
            "query": query,
            "format": "json",
            "resultType": "core",
            "pageSize": MAX_RESULTS_PER_SOURCE,
            "sort_date": "y",
        },
    )
    data = request_json(url)
    articles = []
    for record in data.get("resultList", {}).get("result", []):
        doi = record.get("doi") or ""
        pmid = record.get("pmid") or ""
        journal_info = record.get("journalInfo") or {}
        url = (
            "https://doi.org/{}".format(doi)
            if doi
            else "https://europepmc.org/article/MED/{}".format(pmid or record.get("id", ""))
        )
        normalized = normalize_article(
            record.get("title"),
            url,
            "Europe PMC",
            record.get("firstPublicationDate") or journal_info.get("printPublicationDate"),
            doi=doi,
            identifiers={"pmid": pmid} if pmid else {},
            journal=record.get("journalTitle"),
            authors=record.get("authorString"),
            citation_count=record.get("citedByCount", 0),
        )
        if normalized and is_recent(normalized["published_at"], cutoff, now):
            articles.append(normalized)
    return articles


def fetch_openalex(now):
    cutoff = now - timedelta(days=SEARCH_WINDOW_DAYS)
    url = _query_url(
        "https://api.openalex.org/works",
        {
            "search": "cannabis",
            "filter": "from_publication_date:{},to_publication_date:{},language:en".format(
                format_date(cutoff), format_date(now)
            ),
            "sort": "publication_date:desc",
            "per-page": MAX_RESULTS_PER_SOURCE,
            "select": "id,doi,title,publication_date,cited_by_count,language,ids,primary_location",
        },
    )
    data = request_json(url)
    articles = []
    for record in data.get("results", []):
        ids = record.get("ids") or {}
        doi = record.get("doi") or ids.get("doi") or ""
        work_id = record.get("id") or ""
        location = record.get("primary_location") or {}
        landing_url = location.get("landing_page_url") or ""
        article_url = (
            "https://doi.org/{}".format(doi.replace("https://doi.org/", ""))
            if doi
            else landing_url or work_id
        )
        normalized = normalize_article(
            record.get("title"),
            article_url,
            "OpenAlex",
            record.get("publication_date"),
            doi=doi,
            identifiers={"openalex": work_id} if work_id else {},
            citation_count=record.get("cited_by_count", 0),
        )
        if normalized and is_recent(normalized["published_at"], cutoff, now):
            articles.append(normalized)
    return articles


def fetch_semantic_scholar(now):
    cutoff = now - timedelta(days=SEARCH_WINDOW_DAYS)
    headers = {}
    api_key = os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()
    if api_key:
        headers["x-api-key"] = api_key
    url = _query_url(
        "https://api.semanticscholar.org/graph/v1/paper/search",
        {
            "query": "cannabis",
            "limit": MAX_RESULTS_PER_SOURCE,
            "fields": "title,year,publicationDate,citationCount,externalIds,url",
        },
    )
    data = request_json(url, headers=headers)
    articles = []
    for record in data.get("data", []):
        if not is_english_record(record):
            continue
        external_ids = record.get("externalIds") or {}
        paper_id = record.get("paperId") or ""
        doi = external_ids.get("DOI") or ""
        published = record.get("publicationDate")
        if not published and record.get("year"):
            published = "{}-01-01".format(record["year"])
        normalized = normalize_article(
            record.get("title"),
            record.get("url") or "https://www.semanticscholar.org/paper/{}".format(paper_id),
            "Semantic Scholar",
            published,
            doi=doi,
            identifiers={
                key.casefold(): value
                for key, value in {
                    "semantic_scholar": paper_id,
                    "pmid": external_ids.get("PubMed"),
                    "arxiv": external_ids.get("ArXiv"),
                }.items()
                if value
            },
            citation_count=record.get("citationCount", 0),
        )
        if normalized and is_recent(normalized["published_at"], cutoff, now):
            articles.append(normalized)
    return articles


def fetch_core(now):
    cutoff = now - timedelta(days=SEARCH_WINDOW_DAYS)
    headers = {}
    api_key = os.environ.get("CORE_API_KEY", "").strip()
    if api_key:
        headers["Authorization"] = "Bearer {}".format(api_key)
    url = _query_url(
        "https://api.core.ac.uk/v3/search/works/",
        {
            "q": "cannabis",
            "limit": MAX_RESULTS_PER_SOURCE,
            "sort": "publishedDate:desc",
        },
    )
    data = request_json(url, headers=headers)
    articles = []
    for record in data.get("results", []):
        if not is_english_record(record):
            continue
        doi = record.get("doi") or ""
        core_id = record.get("id")
        published = record.get("publishedDate") or record.get("yearPublished")
        url = (
            "https://doi.org/{}".format(doi)
            if doi
            else "https://core.ac.uk/works/{}".format(core_id)
            if core_id
            else record.get("downloadUrl", "")
        )
        normalized = normalize_article(
            record.get("title"),
            url,
            "CORE",
            published,
            doi=doi,
            identifiers={"core": core_id} if core_id else {},
            journal=record.get("publisher")
            or ((record.get("journals") or [{}])[0].get("title", "")),
            authors=", ".join(
                author.get("name", "")
                for author in record.get("authors", [])
                if author.get("name")
            ),
            citation_count=record.get("citationCount", 0),
        )
        if normalized and is_recent(normalized["published_at"], cutoff, now):
            articles.append(normalized)
    return articles


def fetch_arxiv(now):
    cutoff = now - timedelta(days=SEARCH_WINDOW_DAYS)
    url = _query_url(
        "https://export.arxiv.org/api/query",
        {
            "search_query": "all:cannabis OR all:marijuana OR all:hemp",
            "start": 0,
            "max_results": MAX_RESULTS_PER_SOURCE,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        },
    )
    try:
        root = ElementTree.fromstring(request_url(url))
    except ElementTree.ParseError as error:
        raise RuntimeError("arXiv returned invalid XML: {}".format(error)) from error
    namespace = {"atom": "http://www.w3.org/2005/Atom"}
    articles = []
    for entry in root.findall("atom:entry", namespace):
        title = " ".join((entry.findtext("atom:title", default="", namespaces=namespace)).split())
        if not is_english_record({"title": title}):
            continue
        paper_url = entry.findtext("atom:id", default="", namespaces=namespace)
        published = entry.findtext("atom:published", default="", namespaces=namespace)
        arxiv_id = paper_url.rsplit("/", 1)[-1]
        authors = ", ".join(
            author.findtext("atom:name", default="", namespaces=namespace)
            for author in entry.findall("atom:author", namespace)
        )
        normalized = normalize_article(
            title,
            paper_url,
            "arXiv",
            published,
            identifiers={"arxiv": arxiv_id},
            authors=authors,
        )
        if normalized and is_recent(normalized["published_at"], cutoff, now):
            articles.append(normalized)
    return articles


def clean_metadata(value):
    return html.unescape(re.sub(r"<[^>]*>", "", str(value or ""))).strip()


def fetch_commons_images(limit):
    if limit <= 0:
        return []
    url = _query_url(
        "https://commons.wikimedia.org/w/api.php",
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


PROVIDERS = (
    ("PubMed / NCBI E-utilities", fetch_pubmed),
    ("Europe PMC", fetch_europe_pmc),
    ("OpenAlex", fetch_openalex),
    ("Semantic Scholar", fetch_semantic_scholar),
    ("CORE", fetch_core),
    ("arXiv", fetch_arxiv),
)


def collect_news(now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    cutoff = now - timedelta(days=SEARCH_WINDOW_DAYS)
    articles = []
    provider_errors = []
    successful_providers = 0

    for provider_name, fetch_provider in PROVIDERS:
        try:
            articles.extend(fetch_provider(now))
        except (RuntimeError, ValueError, KeyError, TypeError, IndexError) as error:
            provider_errors.append("{}: {}".format(provider_name, error))
            continue
        successful_providers += 1

    if successful_providers == 0:
        raise RuntimeError(
            "Could not retrieve research from any provider. {}".format(
                "; ".join(provider_errors)
            )
        )
    for error in provider_errors:
        print("Warning: {}".format(error), file=sys.stderr)

    ranked = merge_articles(
        article
        for article in articles
        if is_recent(article["published_at"], cutoff, now)
        and is_cannabis_paper(article["title"])
    )
    ranked.sort(
        key=lambda article: (
            article["importance_score"],
            article["published_at"],
        ),
        reverse=True,
    )
    selected = ranked[:MAX_NEWS_ITEMS]

    for article in selected:
        article["image"] = None
    try:
        for article, image in zip(selected, fetch_commons_images(len(selected))):
            article["image"] = image
    except (RuntimeError, ValueError, KeyError, TypeError, IndexError) as error:
        print("Warning: Wikimedia Commons images could not be retrieved: {}".format(error), file=sys.stderr)
    return selected


def scheduled_run_is_due(now):
    madrid_time = now.astimezone(ZoneInfo("Europe/Madrid"))
    return madrid_time.hour == 8


def write_news(items, output_path=OUTPUT_PATH, updated_at=None):
    document = {
        "provider": "Academic research APIs",
        "provider_sources": list(API_SOURCES),
        "image_provider": "Wikimedia Commons",
        "updated_at": updated_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "search_window_days": SEARCH_WINDOW_DAYS,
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
    parser = argparse.ArgumentParser(
        description="Discover recent English-language cannabis research papers."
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

    items = collect_news(now=now)
    write_news(items, updated_at=now.isoformat().replace("+00:00", "Z"))
    print("Saved {} research papers to {}.".format(len(items), OUTPUT_PATH))


if __name__ == "__main__":
    main()
