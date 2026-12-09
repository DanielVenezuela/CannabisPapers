# Cannabis Papers

The daily research inbox searches for recent English-language cannabis papers published in the previous 90 days. It queries PubMed / NCBI E-utilities, Europe PMC, OpenAlex, Semantic Scholar, CORE, and arXiv; merges duplicate records by DOI or paper identifier; and ranks up to 20 results using citation counts and appearances across providers. Research metadata and source links are saved in `data/news.json`.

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
4. Open `review.html` on the deployed site. The scheduled job checks at 06:00 and 07:00 UTC and runs only when it is 08:00 in Madrid, accounting for daylight-saving time.

All interface copy and generated working drafts are in English. Drafts are deliberately neutral: they identify the paper but do not claim study findings. Read the original paper, verify its findings and limitations, and write an original summary before publication. Source records link back to the scholarly provider; citation counts and discovery coverage are ranking signals, not a quality assessment.

The review page stores editorial selections and drafts only in the current browser. GitHub Pages is public, and the review page is not password-protected. Nothing is published automatically: selecting a paper is not a publishing action. A later publishing workflow will need a protected editorial store and an explicit approval-to-publish step.

Optional `CORE_API_KEY` and `SEMANTIC_SCHOLAR_API_KEY` GitHub Actions secrets are supported to use provider credentials and their associated quotas. The search also works without these secrets. `tzdata` is used for the Madrid schedule on systems without an IANA timezone database.
