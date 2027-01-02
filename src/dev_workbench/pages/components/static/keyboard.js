let composing = false;

document.addEventListener("compositionstart", () => {
  composing = true;
});
document.addEventListener("compositionend", () => {
  composing = false;
});

function rows() {
  return Array.from(document.querySelectorAll("[data-inbox-row]"));
}

function currentIndex(items) {
  const active = document.activeElement;
  return items.findIndex((row) => row === active || row.contains(active));
}

function focusRow(items, index) {
  const row = items[index];
  if (!(row instanceof HTMLElement)) {
    return;
  }
  row.focus();
}

function submitAction(row, action) {
  const form = row.querySelector(`form[action="/inbox/${action}"]`);
  if (form instanceof HTMLFormElement) {
    form.requestSubmit();
  }
}

document.addEventListener("keydown", (event) => {
  if (composing || event.isComposing || event.keyCode === 229) {
    return;
  }
  const target = event.target;
  if (target instanceof HTMLElement && (target.tagName === "INPUT" || target.tagName === "TEXTAREA")) {
    return;
  }
  const items = rows();
  if (items.length === 0) {
    return;
  }
  const index = Math.max(currentIndex(items), 0);
  if (event.key === "ArrowDown" || event.key === "j") {
    event.preventDefault();
    focusRow(items, Math.min(index + 1, items.length - 1));
    return;
  }
  if (event.key === "ArrowUp" || event.key === "k") {
    event.preventDefault();
    focusRow(items, Math.max(index - 1, 0));
    return;
  }
  const row = items[index];
  if (!(row instanceof HTMLElement)) {
    return;
  }
  if (event.key === "Enter") {
    const link = row.querySelector("a[href]");
    if (link instanceof HTMLAnchorElement) {
      event.preventDefault();
      link.click();
    }
    return;
  }
  if (event.key === "s") {
    event.preventDefault();
    submitAction(row, "seen");
    return;
  }
  if (event.key === "z") {
    event.preventDefault();
    submitAction(row, "snooze");
  }
});
