"use strict";

const $ = (id) => document.getElementById(id);
const METHODS = {
  package: "Installs with pacman",
  appimage: "AppImage, into ~/.local/bin",
  archive: "Unpacks the release into ~/.local/opt",
  script: "Runs the project's install.sh",
  source: "No release yet, clones source",
  custom: "Install command from the author",
};
const state = { apps: [], query: "", category: "All", sort: "stars", listed: false };

// Catalog text comes from strangers' repositories: textContent only, https only.
const https = (url) => (typeof url === "string" && url.startsWith("https://") ? url : "");

function ago(iso) {
  const days = Math.floor((Date.now() - new Date(iso)) / 86400000);
  if (days < 1) return "Updated today";
  const [count, unit] = days < 30 ? [days, "day"]
    : days < 365 ? [Math.floor(days / 30), "month"] : [Math.floor(days / 365), "year"];
  return `Updated ${count} ${unit}${count === 1 ? "" : "s"} ago`;
}

async function copy(text, button) {
  const label = button.dataset.label ??= button.textContent;
  let ok = true;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    ok = false;
  }
  button.textContent = ok ? "Copied!" : "Failed";
  button.classList.add(ok ? "copied" : "failed");
  clearTimeout(button.timer);
  button.timer = setTimeout(() => {
    button.textContent = label;
    button.classList.remove("copied", "failed");
  }, 1600);
}

// Screenshot, then icon, then the app's initial.
function fillShot(link, app) {
  const letter = link.querySelector("span");
  letter.textContent = [...app.name][0]?.toUpperCase() ?? "?";
  const sources = [[https(app.screenshot), ""], [https(app.icon), "icon"]].filter(([url]) => url);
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

function makeCard(app) {
  const card = $("card").content.cloneNode(true).firstElementChild;
  const find = (selector) => card.querySelector(selector);
  const shot = find(".shot");
  shot.href = https(app.repo_url);
  fillShot(shot, app);
  const title = find("h2 a");
  title.textContent = app.name;
  title.href = https(app.repo_url);
  find(".stars").textContent = `★ ${app.stars.toLocaleString("en")}`;
  find(".stars").setAttribute("aria-label", `${app.stars} stars`);
  find(".author").textContent = app.author;
  find(".author").href = `https://github.com/${encodeURIComponent(app.owner)}`;
  find(".description").textContent = app.description || "No description.";
  find(".description").title = app.description;
  find(".badge").textContent = app.category;
  find(".updated").textContent = ago(app.updated);
  find(".license").textContent = app.license;
  find(".method").textContent = METHODS[app.install_method] ?? "";
  find("code").textContent = app.install;
  const button = find("button");
  button.setAttribute("aria-label", `Copy install command for ${app.name}`);
  button.onclick = () => copy(app.install, button);
  return card;
}

function render() {
  const words = state.query.toLowerCase().split(/\s+/).filter(Boolean);
  const pool = state.apps.filter((app) =>
    (!state.listed || app.listed) && words.every((word) => app.haystack.includes(word)));

  const counts = new Map();
  for (const app of pool) counts.set(app.category, (counts.get(app.category) ?? 0) + 1);
  for (const pill of $("categories").children) {
    const name = pill.dataset.category;
    pill.textContent = `${name} ${name === "All" ? pool.length : counts.get(name) ?? 0}`;
    pill.setAttribute("aria-pressed", String(name === state.category));
  }

  const shown = pool.filter((app) => state.category === "All" || app.category === state.category);
  const key = state.sort;
  shown.sort((a, b) => (key === "stars" ? b.stars - a.stars : b[key].localeCompare(a[key])));
  $("result").textContent = shown.length
    ? `${shown.length} app${shown.length === 1 ? "" : "s"}`
    : "No apps match. Try another word or category.";
  $("grid").replaceChildren(...shown.map((app) => app.card ??= makeCard(app)));
}

async function load(name) {
  const response = await fetch(name, { cache: "no-cache" });
  if (!response.ok) throw new Error(`${name}: HTTP ${response.status}`);
  return response.json();
}

async function start() {
  const base = new URL(".", location.href).href;
  $("cli").textContent = `mkdir -p ~/.local/bin && curl -fsSL ${base}oma-hub -o ~/.local/bin/oma-hub && chmod +x ~/.local/bin/oma-hub`;

  $("search").oninput = (event) => { state.query = event.target.value; render(); };
  $("sort").onchange = (event) => { state.sort = event.target.value; render(); };
  $("listed").onchange = (event) => { state.listed = event.target.checked; render(); };
  $("open-help").onclick = () => $("help").showModal();
  $("close-help").onclick = () => $("help").close();
  $("help").onclick = (event) => { if (event.target === $("help")) $("help").close(); };
  for (const button of document.querySelectorAll("[data-copy]")) {
    button.onclick = () => copy($(button.dataset.copy).textContent, button);
  }
  addEventListener("keydown", (event) => {
    if (event.key === "/" && !$("help").open && !event.target.matches("input, select")) {
      event.preventDefault();
      $("search").focus();
    }
  });

  try {
    state.apps = await load("apps.json");
  } catch (error) {
    console.error(error);
    $("result").textContent = location.protocol === "file:"
      ? "Browsers block this page when it is opened as a file. Run: python3 -m http.server"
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
  // Browsers restore form values on reload; follow them.
  state.query = $("search").value;
  state.sort = $("sort").value;
  state.listed = $("listed").checked;
  render();

  const stats = await load("stats.json").catch(() => null);
  if (stats) {
    const when = new Date(stats.last_updated).toLocaleString("en", { dateStyle: "medium", timeStyle: "short" });
    $("stats").textContent = `${stats.total} community apps for Omarchy. Updated ${when}.`;
  }
}

start();
