const STORAGE_KEY = "cannabis-papers-editorial-review-v1";
const newsList = document.querySelector("#news-list");
const reviewStatus = document.querySelector("#review-status");
const itemCount = document.querySelector("#item-count");
const statusFilter = document.querySelector("#status-filter");

let items = [];
let storageErrorMessage = "";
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
		storageErrorMessage = "No se pudieron leer las decisiones guardadas en este navegador.";
		return {};
	}
}

function saveDecisions() {
	try {
		localStorage.setItem(STORAGE_KEY, JSON.stringify(decisions));
	} catch (error) {
		console.error("Could not save editorial decisions.", error);
		storageErrorMessage = "No se pudieron guardar los cambios. Revisa el almacenamiento del navegador.";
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
		return "Fecha no disponible";
	}
	const date = new Date(value);
	return Number.isNaN(date.getTime())
		? "Fecha no disponible"
		: date.toLocaleString("es-ES", { dateStyle: "medium", timeStyle: "short" });
}

function createStoryLink(item) {
	const linkUrl = safeHttpsUrl(item.url);
	if (!linkUrl) {
		return makeElement("p", "review-error", "El enlace de esta noticia no es válido.");
	}
	const link = makeElement("a", "review-source-link", item.source || "Abrir fuente original");
	link.href = linkUrl;
	link.target = "_blank";
	link.rel = "noopener noreferrer";
	return link;
}

function updateItem(item, card, status) {
	const spanishSummary = card.querySelector('[name="summary-es"]').value.trim();
	const englishSummary = card.querySelector('[name="summary-en"]').value.trim();
	const previous = decisions[item.url] || {};
	decisions[item.url] = {
		status: status || previous.status || "pending",
		summaryEs: spanishSummary,
		summaryEn: englishSummary,
	};
	if (saveDecisions()) {
		reviewStatus.textContent = "Cambios guardados en este navegador.";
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
	const title = makeElement("h2", "", item.title || "Noticia sin título");
	const statusLabels = {
		pending: "Pendiente",
		selected: "Seleccionada",
		discarded: "Descartada",
	};
	const badge = makeElement("span", `review-badge ${getStatus(item)}`, statusLabels[getStatus(item)]);
	header.append(title, badge);
	card.append(header);

	const metadata = makeElement("p", "review-metadata", `${item.article_language || item.search_language || ""} · ${formatDate(item.published_at)}`);
	card.append(metadata, createStoryLink(item));

	const fields = makeElement("div", "review-draft-fields");
	const saved = decisions[item.url] || {};
	[
		["summary-es", "Resumen original en español", saved.summaryEs || ""],
		["summary-en", "Original summary in English", saved.summaryEn || ""],
	].forEach(([name, labelText, value]) => {
		const label = makeElement("label", "", labelText);
		const textarea = makeElement("textarea");
		textarea.name = name;
		textarea.rows = 4;
		textarea.maxLength = 1000;
		textarea.placeholder = "Escribe un resumen factual y breve con tus propias palabras.";
		textarea.value = value;
		label.append(textarea);
		fields.append(label);
	});
	card.append(fields);

	const actions = makeElement("div", "review-actions");
	addButton(actions, "Guardar borrador", "button secondary", () => updateItem(item, card));
	addButton(actions, "Seleccionar", "button", () => updateItem(item, card, "selected"));
	addButton(actions, "Descartar", "button secondary", () => updateItem(item, card, "discarded"));
	addButton(actions, "Copiar resumen y cita", "button secondary", async () => {
		const spanishSummary = card.querySelector('[name="summary-es"]').value.trim();
		const englishSummary = card.querySelector('[name="summary-en"]').value.trim();
		if (!spanishSummary && !englishSummary) {
			reviewStatus.textContent = "Escribe un resumen antes de copiarlo.";
			return;
		}
		const previous = decisions[item.url] || {};
		decisions[item.url] = {
			status: previous.status || "pending",
			summaryEs: spanishSummary,
			summaryEn: englishSummary,
		};
		if (!saveDecisions()) {
			return;
		}
		const summary = [
			`Titular original: ${item.title}`,
			spanishSummary ? `ES: ${spanishSummary}` : "",
			englishSummary ? `EN: ${englishSummary}` : "",
			`Fuente: ${item.source || "Medio original"}`,
			`Enlace: ${item.url}`,
			"Datos de búsqueda: GDELT (https://www.gdeltproject.org/)",
		].filter(Boolean).join("\n\n");
		try {
			await navigator.clipboard.writeText(summary);
			reviewStatus.textContent = "Resumen y atribución copiados.";
		} catch (error) {
			console.error("Could not copy the selected summary.", error);
			reviewStatus.textContent = "No se pudo copiar. Comprueba los permisos del portapapeles del navegador.";
		}
	});
	card.append(actions);
	return card;
}

function renderItems() {
	const filter = statusFilter.value;
	const visibleItems = items.filter((item) => filter === "all" || getStatus(item) === filter);
	newsList.replaceChildren(...visibleItems.map(createCard));
	itemCount.textContent = `${visibleItems.length} de ${items.length} noticias`;
	if (storageErrorMessage) {
		reviewStatus.textContent = storageErrorMessage;
	} else if (items.length === 0) {
		reviewStatus.textContent = "Todavía no hay resultados. Ejecuta la búsqueda manual desde GitHub Actions o espera a la próxima actualización.";
	} else if (visibleItems.length === 0) {
		reviewStatus.textContent = "No hay noticias para este filtro.";
	}
}

async function loadNews() {
	try {
		const response = await fetch("data/news.json", { cache: "no-store" });
		if (!response.ok) {
			throw new Error(`News data request failed with status ${response.status}`);
		}
		const data = await response.json();
		if (!Array.isArray(data.items)) {
			throw new Error("News data has an invalid format.");
		}
		items = data.items.filter((item) => item && typeof item.url === "string" && safeHttpsUrl(item.url));
		renderItems();
		if (data.updated_at && !storageErrorMessage) {
			reviewStatus.textContent = `Última búsqueda: ${formatDate(data.updated_at)}.`;
		}
	} catch (error) {
		console.error("Could not load the news inbox.", error);
		if (!storageErrorMessage) {
			reviewStatus.textContent = "No se pudieron cargar las noticias. Comprueba que la búsqueda diaria se haya ejecutado.";
		}
	}
}

statusFilter.addEventListener("change", renderItems);
loadNews();
