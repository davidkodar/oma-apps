"use strict";

// "Back to apps" returns to the exact place in the store when the visitor came
// from there. Someone who opened a shared link just gets the store's front page.
const back = document.querySelector("[data-back]");
if (document.referrer.split(/[?#]/)[0].replace(/index\.html$/, "") === back.href) {
  back.href = document.referrer; // keeps the filters when opened in a new tab
  back.onclick = (event) => {
    if (history.length > 1 && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
      event.preventDefault();
      history.back();
    }
  };
}

for (const element of document.querySelectorAll("[data-activity]")) {
  const { level, text } = activity(element.dataset.activity);
  element.className = `activity ${level}`;
  element.title = element.textContent;
  element.textContent = text;
}
for (const button of document.querySelectorAll("[data-share]")) {
  button.onclick = () => copy(location.href, button);
}
for (const image of document.querySelectorAll("img")) {
  const drop = () => (image.closest(".gallery a") ?? image).remove();
  if (image.complete && !image.naturalWidth && image.loading !== "lazy") drop();
  else image.onerror = drop;
}
