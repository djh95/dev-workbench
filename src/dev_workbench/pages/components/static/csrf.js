document.addEventListener("submit", (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || form.method.toLowerCase() !== "post") {
    return;
  }
  const token = document.querySelector('meta[name="csrf-token"]')?.getAttribute("content");
  if (!token) {
    return;
  }
  event.preventDefault();
  fetch(form.action, {
    method: "POST",
    headers: { "X-CSRF-Token": token },
    body: new FormData(form),
    credentials: "same-origin",
  })
    .then((response) => response.text())
    .then((html) => {
      document.open();
      document.write(html);
      document.close();
    });
});
