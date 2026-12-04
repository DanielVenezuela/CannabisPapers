# Cannabis Papers

The site includes a daily news-discovery inbox. It searches GDELT for English- and Spanish-language cannabis coverage from the previous 24 hours and saves at most 20 article titles, publication domains, dates, and source links to `data/news.json`. It does not download article text or images.

## Publish with GitHub Pages

1. Put this folder in a GitHub repository and push it to GitHub.
2. In the repository, open **Settings → Pages** and set the build source to **GitHub Actions**.
3. Open **Actions → Daily cannabis news → Run workflow** once to fetch up to 20 headlines and deploy the site.
4. Open `review.html` on the deployed site to review results. The scheduled job checks at 06:00 and 07:00 UTC and runs only when it is 08:00 in Madrid, accounting for daylight-saving time.

The review page lets you save Spanish and English summaries, select or discard a story, and copy a summary with its source link. These editorial decisions are stored only in the current browser and do not sync between devices. The workflow never publishes a selected story automatically. GitHub Pages is public; the review page is not password-protected.

GDELT data is open for reuse with attribution. The original article remains the publisher's work: check its terms and permissions before republishing, write an original summary, and credit/link to the original source.
