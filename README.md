# Cannabis Papers

The daily research inbox queries PubMed / NCBI E-utilities for English-language cannabis papers published in the previous 90 days. PubMed sorts results by publication date, newest first. Each run adds at most ten new papers to the accumulating archive in `data/news.json`; their PubMed IDs and DOIs are stored so later runs do not repeat them. The archive starts with the papers already in the file and grows with future runs; it does not backfill older PubMed history.

The inbox also requests an illustrative image from the Wikimedia Commons API for each result. Commons files are free to reuse under the individual license shown with the image, but some require attribution or share-alike terms. The review card links to the original file page and license; verify these terms before reuse. No paid image API or API key is required.

## Run locally

```powershell
python scripts/fetch_news.py
python -m http.server 8000
```

Open `http://localhost:8000/review.html` to review the research inbox.

## Publish with GitHub Pages

1. Put this folder in a GitHub repository and push it to GitHub.
2. In the repository, open **Settings → Pages** and set the build source to **GitHub Actions**.
3. Open **Actions → Daily cannabis research → Run workflow** to fetch and deploy the latest papers.
4. Open `review.html` on the deployed site. The scheduled job checks at 06:00 and 07:00 UTC and runs only when it is 08:00 in Madrid, accounting for daylight-saving time. Only one of those checks runs the search each day.

All interface copy and generated working drafts are in English. Drafts are deliberately neutral: they identify the paper but do not claim study findings. Read the original paper, verify its findings and limitations, and write an original summary before publication. Papers are ordered by publication date, newest first; this is a sorting rule, not a quality assessment.

The review page stores editorial selections and drafts only in the current browser. Selected papers appear on the home page and have a detail page in that same browser; this does not publish those selections to other visitors or synchronize them to GitHub. GitHub Pages is public, and the review page is not password-protected.

PubMed E-utilities is used for paper discovery; Wikimedia Commons supplies the illustrative photos. The daily search makes a small number of API requests and does not require an API key. `tzdata` is used for the Madrid schedule on systems without an IANA timezone database.
