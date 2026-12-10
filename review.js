const STORAGE_KEY = "cannabis-papers-editorial-review-v1";
const newsList = document.querySelector("#news-list");
const reviewStatus = document.querySelector("#review-status");
const itemCount = document.querySelector("#item-count");
const statusFilter = document.querySelector("#status-filter");

let items = [];
let storageErrorMessage = "";
let discoveryProvider = "academic research APIs";
let decisions = loadDecisions();

function loadDecisions() {
	try {
		const saved = localStorage.getItem(STORAGE_KEY);
		const parsed = saved ? JSON.parse(saved) : {};
		if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
			throw new TypeError("Saved review data must be an object.");
		}
		return parsed;
	} catch (error) {
		console.error("Could not read saved editorial decisions.", error);
		storageErrorMessage = "Could not read saved decisions from this browser.";
		return {};
	}
}

function saveDecisions() {
	try {
		localStorage.setItem(STORAGE_KEY, JSON.stringify(decisions));
	} catch (error) {
		console.error("Could not save editorial decisions.", error);
		storageErrorMessage = "Could not save changes. Check this browser's storage settings.";
		return false;
	}
	storageErrorMessage = "";
	return true;
}

function safeHttpsUrl(value) {
	try {
		const url = new URL(value);
		return url.protocol === "https:" ? url.href : null;
	} catch {
		return null;
	}
}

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

function getStatus(item) {
	return decisions[item.url]?.status || "pending";
}

function formatDate(value) {
	if (!value) {
		return "Date unavailable";
	}
	const date = new Date(value);
	return Number.isNaN(date.getTime())
		? "Date unavailable"
		: date.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
}

function createStoryLink(item) {
	const linkUrl = safeHttpsUrl(item.url);
	if (!linkUrl) {
		return makeElement("p", "review-error", "This paper's source link is invalid.");
	}
	const link = makeElement("a", "review-source-link", `Read paper at ${item.source || "source"}`);
	link.href = linkUrl;
	link.target = "_blank";
	link.rel = "noopener noreferrer";
	return link;
}

function createImageCredit(image) {
	const credit = makeElement("p", "review-image-credit");
	const artist = image.credit || "Wikimedia Commons contributor";
	credit.append(document.createTextNode(`Illustrative image: ${artist} · `));

	const pageUrl = safeHttpsUrl(image.page_url);
	const pageLink = makeElement("a", "", "image source");
	if (pageUrl) {
		pageLink.href = pageUrl;
		pageLink.target = "_blank";
		pageLink.rel = "noopener noreferrer";
		credit.append(pageLink, document.createTextNode(" · "));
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

function createPaperImage(item) {
	const imageUrl = safeHttpsUrl(item.image?.url);
	if (!imageUrl) {
		return null;
	}
	const figure = makeElement("figure", "review-image");
	const image = makeElement("img");
	image.src = imageUrl;
	image.alt = item.image.alt || "Illustrative cannabis research image";
	image.loading = "lazy";
	figure.append(image, createImageCredit(item.image));
	return figure;
}

function updateItem(item, card, status) {
	const summary = card.querySelector('[name="summary-en"]').value.trim();
	const previous = decisions[item.url] || {};
	const nextStatus = status || previous.status || "pending";
	decisions[item.url] = {
		status: nextStatus,
		summaryEn: summary,
		selectedAt: nextStatus === "selected"
			? (status === "selected" || !previous.selectedAt ? new Date().toISOString() : previous.selectedAt)
			: previous.selectedAt,
	};
	if (saveDecisions()) {
		reviewStatus.textContent = "Changes saved in this browser.";
		renderItems();
	}
}

function addButton(container, label, className, onClick) {
	const button = makeElement("button", className, label);
	button.type = "button";
	button.addEventListener("click", onClick);
	container.append(button);
	return button;
}

function createCard(item) {
	const card = makeElement("article", "review-item");
	card.dataset.itemUrl = item.url;

	const header = makeElement("div", "review-item-header");
	const title = makeElement("h2", "", item.title || "Untitled paper");
	const statusLabels = {
		pending: "Pending",
		selected: "Selected",
		discarded: "Discarded",
	};
	const badge = makeElement("span", `review-badge ${getStatus(item)}`, statusLabels[getStatus(item)]);
	header.append(title, badge);
	card.append(header);

	const metadata = [
		item.source || "",
		item.journal || "",
		formatDate(item.published_at),
		Number.isFinite(item.citation_count) && item.citation_count > 0
			? `${item.citation_count} citations`
			: "",
	].filter(Boolean).join(" · ");
	card.append(makeElement("p", "review-metadata", metadata), createStoryLink(item));
	if (item.image) {
		const image = createPaperImage(item);
		if (image) {
			card.append(image);
		}
	}
	if (item.authors) {
		card.append(makeElement("p", "review-metadata", `Authors: ${item.authors}`));
	}
	if (item.sources?.length > 1) {
		card.append(makeElement("p", "review-metadata", `Also indexed by: ${item.sources.join(", ")}`));
	}

	const fields = makeElement("div", "review-draft-fields");
	const saved = decisions[item.url] || {};
	const summary = makeElement("textarea");
	summary.name = "summary-en";
	summary.rows = 5;
	summary.maxLength = 1000;
	summary.placeholder = "Write a concise, factual English summary in your own words.";
	summary.value = Object.prototype.hasOwnProperty.call(saved, "summaryEn")
		? saved.summaryEn
		: item.draft_summary || "";
	const label = makeElement("label", "", "Working summary in English — verify and rewrite before publication");
	label.append(summary);
	fields.append(label);
	card.append(fields);

	const actions = makeElement("div", "review-actions");
	addButton(actions, "Save draft", "button secondary", () => updateItem(item, card));
	addButton(actions, "Select", "button", () => updateItem(item, card, "selected"));
	addButton(actions, "Discard", "button secondary", () => updateItem(item, card, "discarded"));
	addButton(actions, "Copy summary and citation", "button secondary", async () => {
		const summaryText = summary.value.trim();
		if (!summaryText) {
			reviewStatus.textContent = "Write a summary before copying it.";
			return;
		}
		const previous = decisions[item.url] || {};
		decisions[item.url] = {
			status: previous.status || "pending",
			summaryEn: summaryText,
			selectedAt: previous.selectedAt,
		};
		if (!saveDecisions()) {
			return;
		}
		const citation = [
			item.title,
			item.authors ? `Authors: ${item.authors}` : "",
			item.journal ? `Journal: ${item.journal}` : "",
			`Working summary: ${summaryText}`,
			`Source: ${item.source || "Academic paper"}`,
			`Paper: ${item.url}`,
			`Discovery: ${discoveryProvider}`,
		].filter(Boolean).join("\n\n");
		try {
			await navigator.clipboard.writeText(citation);
			reviewStatus.textContent = "Summary and citation copied.";
		} catch (error) {
			console.error("Could not copy the selected summary.", error);
			reviewStatus.textContent = "Could not copy. Check this browser's clipboard permissions.";
		}
	});
	card.append(actions);
	return card;
}

function renderItems() {
	const filter = statusFilter.value;
	const visibleItems = items.filter((item) => filter === "all" || getStatus(item) === filter);
	newsList.replaceChildren(...visibleItems.map(createCard));
	itemCount.textContent = `${visibleItems.length} of ${items.length} papers`;
	if (storageErrorMessage) {
		reviewStatus.textContent = storageErrorMessage;
	} else if (items.length === 0) {
		reviewStatus.textContent = "No papers yet. Run the research search from GitHub Actions or wait for the next update.";
	} else if (visibleItems.length === 0) {
		reviewStatus.textContent = "No papers match this filter.";
	}
}

async function loadNews() {
	try {
		const response = await fetch("data/news.json", { cache: "no-store" });
		if (!response.ok) {
			throw new Error(`Research data request failed with status ${response.status}`);
		}
		const data = await response.json();
		if (!Array.isArray(data.items)) {
			throw new Error("Research data has an invalid format.");
		}
		if (typeof data.provider === "string") {
			discoveryProvider = data.provider;
		}
		items = data.items.filter((item) => item && typeof item.url === "string" && safeHttpsUrl(item.url));
		renderItems();
		if (data.updated_at && !storageErrorMessage) {
			reviewStatus.textContent = `Last search: ${formatDate(data.updated_at)}.`;
		}
	} catch (error) {
		console.error("Could not load the research inbox.", error);
		if (!storageErrorMessage) {
			reviewStatus.textContent = "Could not load papers. Check whether the scheduled search has run.";
		}
	}
}

statusFilter.addEventListener("change", renderItems);
loadNews();
