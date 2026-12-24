"use strict";

const METHODS = {
  package: "Installs with pacman, needs admin rights",
  appimage: "AppImage, into ~/.local/bin",
  archive: "Unpacks the release into ~/.local/opt",
  script: "Runs the project's install.sh, read it first",
  source: "No download yet, needs manual setup",
  unpack: "Unpacks only, start it yourself",
  custom: "Install command from the author",
};
const ADMIN = /\b(sudo|doas|pkexec|yay|paru|pacman)\b/;
const YOUNG_DAYS = 30;
const state = { apps: [], query: "", category: "All", sort: "updated", newStart: 0 };
const CHECKS = {
  ready: (app) => app.ready,
  active: (app) => activity(app.updated).level === "active",
  listed: (app) => app.listed,
};
const NEW_DAYS = 60;

// Catalog text comes from strangers' repositories: textContent only, https only.
const https = (url) => (typeof url === "string" && url.startsWith("https://") ? url : "");

// Screenshot, then icon, then the app's initial.
function fillShot(link, app) {
  const letter = link.querySelector("span");
  letter.textContent = [...app.name][0]?.toUpperCase() ?? "?";
  const sources = [[https(app.screenshots[0]), ""], [https(app.icon), "icon"]].filter(([url]) => url);
  const next = () => {
    const source = sources.shift();
    if (!source) return link.replaceChildren(letter);
    const image = new Image();
    image.loading = "lazy";
    image.decoding = "async";
    image.alt = "";
    image.className = source[1];
    image.onerror = next;
    image.src = source[0];
    link.replaceChildren(image);
  };
  next();
}

const pageOf = (app) => `app/${app.id.split("/").map(encodeURIComponent).join("/")}/`;

// Remember where the visitor was, so coming back continues from there.
function remember(event, app) {
  if (event.ctrlKey || event.metaKey || event.shiftKey) return; // opens elsewhere
  history.replaceState({ last: app.id, scroll: scrollY, newStart: state.newStart }, "");
  highlight(app.id);
}

function highlight(id) {
  for (const card of document.querySelectorAll(".card.last")) card.classList.remove("last");
  for (const app of state.apps) if (app.id === id) app.card?.classList.add("last");
}

// Search and filters live in the address, so they survive leaving the page and can be shared.
function saveAddress() {
  const params = new URLSearchParams();
  if (state.query.trim()) params.set("q", state.query.trim());
  if (state.category !== "All") params.set("category", state.category);
  if (state.sort !== "updated") params.set("sort", state.sort);
  for (const name of Object.keys(CHECKS)) if ($(name).checked) params.set(name, "1");
  const query = params.toString();
  if (query !== location.search.slice(1)) {
    history.replaceState(history.state, "", query ? `?${query}` : location.pathname);
  }
}

function readAddress(categories) {
  const params = new URLSearchParams(location.search);
  $("search").value = state.query = params.get("q") ?? "";
  if (categories.includes(params.get("category"))) state.category = params.get("category");
  const sorts = [...$("sort").options].map((option) => option.value);
  if (state.category === "New") state.sort = "added";
  if (sorts.includes(params.get("sort"))) state.sort = params.get("sort");
  $("sort").value = state.sort;
  for (const name of Object.keys(CHECKS)) $(name).checked = params.get(name) === "1";
}

function makeCard(app) {
  const card = $("card").content.cloneNode(true).firstElementChild;
  const find = (selector) => card.querySelector(selector);
  const shot = find(".shot");
  shot.href = pageOf(app);
  shot.onclick = (event) => remember(event, app);
  fillShot(shot, app);
  const title = find("h2 a");
  title.textContent = app.name;
  title.href = pageOf(app);
  title.onclick = (event) => remember(event, app);
  find(".stars").textContent = `★ ${app.stars.toLocaleString("en")}`;
  find(".stars").setAttribute("aria-label", `${app.stars} stars`);
  find(".author").textContent = app.author;
  find(".author").href = `https://github.com/${encodeURIComponent(app.owner)}`;
  find(".description").textContent = app.description || "No description.";
  find(".description").title = app.description;
  find(".badge").textContent = app.category;
  const { level, text } = activity(app.updated);
  find(".activity").textContent = text;
  find(".activity").classList.add(level);
  find(".license").textContent = app.license;
  find(".method").textContent = METHODS[app.install_method === "archive" && !app.run ? "unpack" : app.install_method] ?? "";
  if (app.install_method === "custom" && ADMIN.test(app.install)) find(".method").textContent += ", needs admin rights";
  find(".method").classList.toggle("caution", ["script", "source"].includes(app.install_method) || ADMIN.test(app.install));
  const age = Math.floor((Date.now() - new Date(app.created)) / 86400000);
  if (age < YOUNG_DAYS) find(".young").textContent = `New project, started ${age} day${age === 1 ? "" : "s"} ago`;
  find("code").textContent = app.install;
  const button = find("button");
  button.setAttribute("aria-label", `Copy install command for ${app.name}`);
  button.onclick = () => copy(app.install, button);
  return card;
}

// Joined lately and can be installed. The New section and the New category share this.
const isNew = (app) => app.ready && Date.now() - new Date(app.added) < NEW_DAYS * 86400000;

// Apps their authors listed come first, whatever their star count.
function fillNew() {
  const latest = state.apps.filter(isNew)
    .sort((a, b) => b.listed - a.listed || b.added.localeCompare(a.added));
  $("new-row").replaceChildren(...latest.map((app) => {
    const card = makeCard(app);
    card.classList.add("compact");
    return card;
  }));
  $("new-all").textContent = `See all ${latest.length}`;
}

// Show one page of whole cards: one row, or a few where a row holds only one or two.
function showNew(step = 0) {
  const cards = [...$("new-row").children];
  if ($("new").hidden || !cards.length) return;
  const columns = getComputedStyle($("new-row")).gridTemplateColumns.split(" ").length;
  const size = columns * ({ 1: 3, 2: 2 }[columns] ?? 1);
  const pages = Math.ceil(cards.length / size);
  const page = Math.min(Math.max(Math.floor(state.newStart / size) + step, 0), pages - 1);
  if (step) state.newStart = page * size;
  cards.forEach((card, index) => { card.hidden = Math.floor(index / size) !== page; });
  $("new-page").textContent = `${page + 1} of ${pages}`;
  $("new-prev").disabled = page === 0;
  $("new-next").disabled = page === pages - 1;
}

const inCategory = (app, name) =>
  name === "All" || (name === "New" ? isNew(app) : app.category === name);

function chooseCategory(name) {
  // New reads best newest first; put the usual order back afterwards.
  if (name === "New") state.sort = "added";
  else if (state.category === "New" && state.sort === "added") state.sort = "updated";
  $("sort").value = state.sort;
  state.category = name;
  render();
}

// In the visitor's own time zone. Many Europeans run their browser in American English,
// so there the time zone decides on 24-hour time; elsewhere the browser's language does.
function localTime(date, language = navigator.language) {
  const { timeZone, hour12 } = new Intl.DateTimeFormat(language, { hour: "numeric" }).resolvedOptions();
  const english = language.startsWith("en") ? language : "en-US";
  const locale = hour12 && !timeZone.startsWith("Europe/") ? english : "en-GB";
  return date.toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" });
}

function render() {
  const checks = Object.keys(CHECKS).filter((name) => $(name).checked);
  const words = state.query.toLowerCase().split(/\s+/).filter(Boolean);
  const pool = state.apps.filter((app) =>
    checks.every((name) => CHECKS[name](app)) && words.every((word) => app.haystack.includes(word)));

  for (const pill of $("categories").children) {
    const name = pill.dataset.category;
    pill.textContent = `${name} ${pool.filter((app) => inCategory(app, name)).length}`;
    pill.setAttribute("aria-pressed", String(name === state.category));
  }

  $("new").hidden = Boolean(words.length || checks.length || state.category !== "All" || !$("new-row").children.length);

  showNew();

  const shown = pool.filter((app) => inCategory(app, state.category));
  const key = state.sort;
  shown.sort((a, b) => (key === "stars" ? b.stars - a.stars : b[key].localeCompare(a[key])));
  // The category buttons speak for themselves; ticked boxes and searches are easy to forget.
  const narrowed = words.length > 0 || checks.length > 0;
  $("clear").hidden = !narrowed;
  $("result").textContent = shown.length
    ? `${shown.length}${narrowed ? ` of ${state.apps.length}` : ""} app${shown.length === 1 && !narrowed ? "" : "s"}`
    : "No apps match. Try another word or category.";
  $("grid").replaceChildren(...shown.map((app) => app.card ??= makeCard(app)));
  saveAddress();
}

async function load(name) {
  const response = await fetch(name, { cache: "no-cache" });
  if (!response.ok) throw new Error(`${name}: HTTP ${response.status}`);
  return response.json();
}

async function start() {
  history.scrollRestoration = "manual";
  const base = new URL(".", location.href).href;
  $("cli").textContent = `mkdir -p ~/.local/bin && curl -fsSL ${base}oma-hub -o ~/.local/bin/oma-hub && chmod +x ~/.local/bin/oma-hub`;

  $("search").oninput = (event) => { state.query = event.target.value; render(); };
  $("sort").onchange = (event) => { state.sort = event.target.value; render(); };
  for (const name of Object.keys(CHECKS)) $(name).onchange = render;
  $("open-help").onclick = () => $("help").showModal();
  $("close-help").onclick = () => $("help").close();
  $("help").onclick = (event) => { if (event.target === $("help")) $("help").close(); };
  addEventListener("keydown", (event) => {
    if (event.key === "/" && !$("help").open && !event.target.matches("input, select")) {
      event.preventDefault();
      $("search").focus();
    }
  });

  addEventListener("resize", () => showNew());
  $("clear").onclick = () => {
    $("search").value = state.query = "";
    for (const name of Object.keys(CHECKS)) $(name).checked = false;
    chooseCategory("All");
    $("result").focus({ preventScroll: true }); // the button itself is gone now
  };
  $("new-prev").onclick = () => showNew(-1);
  $("new-next").onclick = () => showNew(1);
  $("new-all").onclick = () => {
    chooseCategory("New");
    $("categories").scrollIntoView({ block: "nearest" });
  };

  try {
    state.apps = await load("apps.json");
  } catch (error) {
    console.error(error);
    $("result").textContent = location.protocol === "file:"
      ? "Browsers block this page when it is opened as a file. In the project folder, run: python3 -m http.server --bind 127.0.0.1"
      : "The app list could not be loaded. Reload the page to try again.";
    return;
  }
  for (const app of state.apps) {
    app.haystack = [app.name, app.id, app.description, app.author, app.category, ...app.tags]
      .join(" ").toLowerCase();
  }
  const names = [...new Set(state.apps.map((app) => app.category))]
    .sort((a, b) => (a === "Community") - (b === "Community") || a.localeCompare(b));
  $("categories").replaceChildren(...["All", "New", ...names].map((name) => {
    const pill = document.createElement("button");
    pill.type = "button";
    pill.dataset.category = name;
    pill.onclick = () => chooseCategory(name);
    return pill;
  }));
  readAddress(["New", ...names]);
  state.newStart = history.state?.newStart ?? 0;
  fillNew();
  render();
  // The browser restores the scroll position before the cards exist, so do it here.
  if (history.state?.last) {
    highlight(history.state.last);
    scrollTo(0, history.state.scroll);
  }

  const stats = await load("stats.json").catch(() => null);
  if (stats) {
    const when = localTime(new Date(stats.last_updated));
    $("stats").textContent = `${stats.total} community apps for Omarchy. Updated ${when}.`;
  }
}

start();
