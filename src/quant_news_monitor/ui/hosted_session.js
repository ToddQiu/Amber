"use strict";
// A workbench left open in another tab must never write into a newly signed-in account.
(() => {
  const member = document.documentElement.dataset.hostedUser;
  const shared = document.documentElement.dataset.sharedBook;
  document.addEventListener("DOMContentLoaded", () => {
    const picker = document.querySelector("#hosted-overview-section");
    if (!picker) return;
    picker.parentElement.hidden = false;
    const overview = picker.closest("[data-view]");
    const selectSection = () => { overview.dataset.section = picker.value; };
    picker.addEventListener("change", selectSection);
    selectSection();
  });
  const fetchRequest = window.fetch.bind(window);
  window.fetch = async (input, options = {}) => {
    const url = new URL(input instanceof Request ? input.url : input, location.href);
    if (url.origin !== location.origin || !url.pathname.startsWith("/api/")) return fetchRequest(input, options);
    const headers = new Headers(options.headers ?? (input instanceof Request ? input.headers : undefined));
    headers.set("X-STock-Workspace", member);
    headers.set("X-STock-Group", document.documentElement.dataset.workspaceGroup || "personal");
    const scoped = shared && (/^\/api\/(?:dashboard$|runtime$|portfolio\/|investment(?:\/|$)|news\/instrument$)/.test(url.pathname)
      || url.pathname === "/api/research/etf"
      || (url.pathname === "/api/research/inputs" && url.searchParams.get("kind") === "etf_holdings")
      || (url.pathname === "/api/research/cards" && url.searchParams.get("shared_book") === shared));
    if (scoped) {
      headers.set("X-STock-Shared-Book", shared);
      const workspace = document.documentElement.dataset.bookWorkspace;
      if (workspace) headers.set("X-STock-Book-Workspace", workspace);
      if (!url.searchParams.has("portfolio_id")) {
        url.searchParams.set("portfolio_id", shared);
        input = input instanceof Request ? new Request(url, input) : url;
      }
    }
    const response = await fetchRequest(input, {...options, headers});
    if (response.status === 401) location.replace("/account");
    if (response.status === 409 && (await response.clone().json().catch(() => ({}))).workspace_changed) location.replace("/");
    if (scoped && response.status === 403 && response.headers.get("X-STock-Shared-Revoked") === "1") {
      location.replace("/?view=portfolio");
    }
    return response;
  };
  document.addEventListener("DOMContentLoaded", async () => {
    try {
      const response = await fetch("/api/release-notice");
      if (!response.ok) return;
      const {notice} = await response.json();
      if (!notice) return;
      const dialog = document.createElement("dialog");
      dialog.id = "release-notice";
      dialog.className = "modal";
      dialog.setAttribute("aria-labelledby", "release-notice-title");
      const form = document.createElement("form");
      form.method = "dialog";
      const date = document.createElement("p");
      date.className = "release-notice-date";
      date.textContent = notice.date;
      const title = document.createElement("h2");
      title.id = "release-notice-title";
      title.textContent = notice.title;
      form.append(date, title);
      for (const item of notice.items) {
        const section = document.createElement("section");
        const heading = document.createElement("h3");
        heading.textContent = item.title;
        const text = document.createElement("p");
        text.textContent = item.text;
        section.append(heading, text);
        form.append(section);
      }
      const actions = document.createElement("div");
      actions.className = "modal-actions";
      const done = document.createElement("button");
      done.className = "primary-button";
      done.textContent = "知道了";
      done.autofocus = true;
      actions.append(done);
      form.append(actions);
      dialog.append(form);
      dialog.addEventListener("close", async () => {
        dialog.remove();
        try {
          const saved = await fetch("/api/release-notice", {
            method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({id: notice.id})
          });
          if (!saved.ok) throw new Error("未保存已读状态");
        } catch (error) { console.warn("更新简讯已读状态未保存，下次打开时会重试", error); }
      }, {once: true});
      const show = () => {
        if (document.hidden || document.querySelector("dialog[open]")) return;
        document.removeEventListener("close", show, true);
        document.removeEventListener("visibilitychange", show);
        document.body.append(dialog);
        dialog.showModal();
      };
      document.addEventListener("close", show, true);
      document.addEventListener("visibilitychange", show);
      show();
    } catch (error) { console.warn("更新简讯暂未加载，下次打开时会重试", error); }
  });
})();
