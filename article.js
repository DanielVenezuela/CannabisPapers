const STORAGE_KEY = "cannabis-papers-editorial-review-v1";
const articleStatus = document.querySelector("#article-status");
const articleDetail = document.querySelector("#article-detail");

function makeElement(tag, className, text) {
	const element = document.createElement(tag);
	if (className) {
		element.className = className;
	}
	if (text !== undefined) {
		element.textContent = text;
	}
	return element;
}

function safeHttpsUrl(value) {
	try {
		const url = new URL(value);
		return url.protocol === "https:" ? url.href : null;
	} catch {
		return null;
	}
}

function imageUrlFor(item, pmid) {
	return safeHttpsUrl(item.image?.url)
		|| `https://picsum.photos/seed/cannabis-paper-${encodeURIComponent(pmid)}/1200/760`;
}

function createImageCredit(image) {
	if (!image) {
		return null;
	}
	const credit = makeElement("figcaption", "article-image-credit");
	credit.append(document.createTextNode(`Illustrative image: ${image.credit || "Wikimedia Commons contributor"} · `));

	const pageUrl = safeHttpsUrl(image.page_url);
	if (pageUrl) {
		const sourceLink = makeElement("a", "", "image source");
		sourceLink.href = pageUrl;
		sourceLink.target = "_blank";
		sourceLink.rel = "noopener noreferrer";
		credit.append(sourceLink, document.createTextNode(" · "));
	}

	const licenseUrl = safeHttpsUrl(image.license_url);
	const licenseText = image.license || "License details";
	if (licenseUrl) {
		const licenseLink = makeElement("a", "", licenseText);
		licenseLink.href = licenseUrl;
		licenseLink.target = "_blank";
		licenseLink.rel = "noopener noreferrer";
		credit.append(licenseLink);
	} else {
		credit.append(document.createTextNode(licenseText));
	}
	return credit;
}

async function loadPaper() {
	const pmid = new URLSearchParams(window.location.search).get("id");
	if (!pmid) {
		articleStatus.textContent = "No paper was specified.";
		return;
	}

	try {
		const [response, saved] = await Promise.all([
			fetch("data/news.json", { cache: "no-store" }),
			Promise.resolve(localStorage.getItem(STORAGE_KEY)),
		]);
		if (!response.ok) {
			throw new Error(`Research data request failed with status ${response.status}`);
		}
		const data = await response.json();
		if (!Array.isArray(data.items)) {
			throw new Error("Research data has an invalid format.");
		}
		const decisions = saved ? JSON.parse(saved) : {};
		if (!decisions || typeof decisions !== "object" || Array.isArray(decisions)) {
			throw new TypeError("Saved review data must be an object.");
		}

		const item = data.items.find((paper) => String(paper?.identifiers?.pmid || "") === pmid);
		if (!item || decisions[item.url]?.status !== "selected") {
			articleStatus.textContent = "This paper is not selected in this browser.";
			return;
		}

		const title = makeElement("h1", "", item.title || "Untitled paper");
		const image = makeElement("img");
		image.src = imageUrlFor(item, pmid);
		image.alt = item.image?.alt || `Illustrative image for ${item.title || "a research paper"}`;
		image.fetchPriority = "high";
		const figure = makeElement("figure", "article-detail-image");
		figure.append(image);
		const credit = createImageCredit(safeHttpsUrl(item.image?.url) ? item.image : null);
		if (credit) {
			figure.append(credit);
		}

		const metadata = [
			item.source || "PubMed",
			item.journal || "",
			item.published_at ? new Date(item.published_at).toLocaleDateString("en-US") : "",
		].filter(Boolean).join(" · ");
		const summaryHeading = makeElement("h2", "", "Summary");
		const summary = makeElement(
			"p",
			"article-detail-summary",
			decisions[item.url].summaryEn || item.draft_summary || "Summary not available."
		);
		const paperUrl = safeHttpsUrl(item.url);
		const sourceLink = makeElement("a", "button", "Read paper at PubMed");
		if (paperUrl) {
			sourceLink.href = paperUrl;
			sourceLink.target = "_blank";
			sourceLink.rel = "noopener noreferrer";
		}

		articleDetail.replaceChildren(
			title,
			makeElement("p", "review-metadata", metadata),
			figure,
			summaryHeading,
			summary,
			sourceLink
		);
		articleDetail.hidden = false;
		articleStatus.textContent = "";
	} catch (error) {
		console.error("Could not load the selected research paper.", error);
		articleStatus.textContent = "Could not load this paper. Check the research data and this browser's storage settings.";
	}
}

loadPaper();
