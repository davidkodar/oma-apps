"use strict";

const METHODS = {
  package: "Installs with pacman",
  appimage: "AppImage, into ~/.local/bin",
  archive: "Unpacks the release into ~/.local/opt",
  script: "Runs the project's install.sh",
  source: "No release yet, clones source",
  unpack: "Unpacks only, start it yourself",
  custom: "Install command from the author",
};
const state = { apps: [], query: "", category: "All", sort: "updated" };
const CHECKS = {
  ready: (app) => app.ready,
  active: (app) => activity(app.updated).level === "active",
  listed: (app) => app.listed,
};
const NEW_COUNT = 16;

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
  sessionStorage.setItem("opened", new URL(pageOf(app), location.href).pathname);
  history.replaceState({ last: app.id, scroll: scrollY }, "");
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
  find("code").textContent = app.install;
  const button = find("button");
  button.setAttribute("aria-label", `Copy install command for ${app.name}`);
  button.onclick = () => copy(app.install, button);
  return card;
}

// The latest apps their authors listed, whatever their star count.
function renderNew() {
  const latest = state.apps.filter((app) => app.listed && app.ready)
    .sort((a, b) => b.added.localeCompare(a.added)).slice(0, NEW_COUNT);
  $("new-row").replaceChildren(...latest.map((app) => {
    const card = makeCard(app);
    card.classList.add("compact");
    return card;
  }));
}

// Show whole rows only: one row, or a few on narrow windows where a row holds one or two.
function fitNew() {
  if ($("new").hidden) return;
  const columns = getComputedStyle($("new-row")).gridTemplateColumns.split(" ").length;
  const count = columns * ({ 1: 3, 2: 2 }[columns] ?? 1);
  [...$("new-row").children].forEach((card, index) => { card.hidden = index >= count; });
}

function render() {
  const checks = Object.keys(CHECKS).filter((name) => $(name).checked);
  const words = state.query.toLowerCase().split(/\s+/).filter(Boolean);
  const pool = state.apps.filter((app) =>
    checks.every((name) => CHECKS[name](app)) && words.every((word) => app.haystack.includes(word)));

  const counts = new Map();
  for (const app of pool) counts.set(app.category, (counts.get(app.category) ?? 0) + 1);
  for (const pill of $("categories").children) {
    const name = pill.dataset.category;
    pill.textContent = `${name} ${name === "All" ? pool.length : counts.get(name) ?? 0}`;
    pill.setAttribute("aria-pressed", String(name === state.category));
  }

  $("new").hidden = Boolean(words.length || checks.length || state.category !== "All" || !state.apps.length);

  fitNew();

  const shown = pool.filter((app) => state.category === "All" || app.category === state.category);
  const key = state.sort;
  shown.sort((a, b) => (key === "stars" ? b.stars - a.stars : b[key].localeCompare(a[key])));
  $("result").textContent = shown.length
    ? `${shown.length} app${shown.length === 1 ? "" : "s"}`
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

  addEventListener("resize", fitNew);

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
  $("categories").replaceChildren(...["All", ...names].map((name) => {
    const pill = document.createElement("button");
    pill.type = "button";
    pill.dataset.category = name;
    pill.onclick = () => { state.category = name; render(); };
    return pill;
  }));
  readAddress(names);
  renderNew();
  render();
  // The browser restores the scroll position before the cards exist, so do it here.
  if (history.state?.last) {
    highlight(history.state.last);
    scrollTo(0, history.state.scroll);
  }

  const stats = await load("stats.json").catch(() => null);
  if (stats) {
    const when = new Date(stats.last_updated).toLocaleString("en", { dateStyle: "medium", timeStyle: "short" });
    $("stats").textContent = `${stats.total} community apps for Omarchy. Updated ${when}.`;
  }
}

start();
