function csrfToken() {
  return document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";
}

function showPostedPage(html) {
  const next = new DOMParser().parseFromString(html, "text/html");
  document.replaceChild(next.documentElement, document.documentElement);
}

document.addEventListener("submit", (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || form.method.toLowerCase() !== "post") {
    return;
  }
  const token = csrfToken();
  if (!token) {
    return;
  }
  event.preventDefault();
  // 隐藏字段 name="action" 会盖住 form.action，必须读属性上的提交地址。
  const action = form.getAttribute("action") || window.location.href;
  fetch(action, {
    method: "POST",
    headers: { "X-CSRF-Token": token },
    body: new FormData(form),
    credentials: "same-origin",
  })
    .then((response) => response.text())
    .then(showPostedPage);
});
