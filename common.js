"use strict";

// Shared by the store page and the app pages.
const $ = (id) => document.getElementById(id);

// How alive a project is, from the last commit on its default branch.
function activity(iso) {
  const days = Math.max(0, Math.floor((Date.now() - new Date(iso)) / 86400000));
  const [count, unit] = days < 30 ? [days, "day"]
    : days < 365 ? [Math.floor(days / 30), "month"] : [Math.floor(days / 365), "year"];
  const ago = days < 1 ? "today" : `${count} ${unit}${count === 1 ? "" : "s"} ago`;
  if (days <= 60) return { level: "active", text: `Updated ${ago}` };
  if (days <= 180) return { level: "quiet", text: `Quiet, updated ${ago}` };
  return { level: "stale", text: `Maybe abandoned, updated ${ago}` };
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

for (const button of document.querySelectorAll("[data-copy]")) {
  button.onclick = () => copy($(button.dataset.copy).textContent, button);
}
