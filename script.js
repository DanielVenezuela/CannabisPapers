const STORAGE_KEY = "cannabis-papers-editorial-review-v1";
const researchList = document.querySelector("#published-research-list");
const researchStatus = document.querySelector("#published-research-status");
const latestTitle = document.querySelector("#homepage-latest-title");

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
	const credit = makeElement("p", "published-card-credit");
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

function createResearchCard(item, decision) {
	const pmid = String(item.identifiers?.pmid || "");
	if (!pmid) {
		return null;
	}

	const card = makeElement("article", "published-card");
	const link = makeElement("a", "published-card-link");
	link.href = `article.html?id=${encodeURIComponent(pmid)}`;

	const image = makeElement("img");
	image.src = imageUrlFor(item, pmid);
	image.alt = item.image?.alt || `Illustrative image for ${item.title || "a research paper"}`;
	image.loading = "lazy";

	const copy = makeElement("div", "published-card-copy");
	copy.append(
		makeElement("p", "category-tag", "RESEARCH · PUBMED"),
		makeElement("h3", "", item.title || "Untitled paper"),
		makeElement("p", "", decision.summaryEn || item.draft_summary || "Summary not available.")
	);
	link.append(image, copy);
	card.append(link);

	const credit = createImageCredit(safeHttpsUrl(item.image?.url) ? item.image : null);
	if (credit) {
		card.append(credit);
	}
	return card;
}

async function loadPublishedResearch() {
	try {
		const response = await fetch("data/news.json", { cache: "no-store" });
		if (!response.ok) {
			throw new Error(`Research data request failed with status ${response.status}`);
		}
		const data = await response.json();
		if (!Array.isArray(data.items)) {
			throw new Error("Research data has an invalid format.");
		}

		const saved = localStorage.getItem(STORAGE_KEY);
		const decisions = saved ? JSON.parse(saved) : {};
		if (!decisions || typeof decisions !== "object" || Array.isArray(decisions)) {
			throw new TypeError("Saved review data must be an object.");
		}

		const selectedItems = data.items.filter((item) => (
			item
			&& typeof item.url === "string"
			&& decisions[item.url]?.status === "selected"
		));
		const mostRecentlySelected = selectedItems.reduce((latest, item) => {
			const selectedAt = Date.parse(decisions[item.url]?.selectedAt || "");
			const latestSelectedAt = latest
				? Date.parse(decisions[latest.url]?.selectedAt || "")
				: Number.NEGATIVE_INFINITY;
			return Number.isNaN(selectedAt) || selectedAt <= latestSelectedAt ? latest : item;
		}, null) || selectedItems[0];
		latestTitle.textContent = mostRecentlySelected?.title || "Research and editorial stories";
		const cards = selectedItems
			.map((item) => createResearchCard(item, decisions[item.url]))
			.filter(Boolean);
		researchList.replaceChildren(...cards);
		researchStatus.textContent = cards.length
			? `${cards.length} selected ${cards.length === 1 ? "paper" : "papers"} visible in this browser.`
			: "No papers selected yet. Select papers in Review papers to show them here in this browser.";
	} catch (error) {
		console.error("Could not load selected research papers.", error);
		researchStatus.textContent = "Could not load selected papers. Check the research data and this browser's storage settings.";
	}
}

loadPublishedResearch();
window.addEventListener("storage", (event) => {
	if (event.key === STORAGE_KEY) {
		loadPublishedResearch();
	}
});
