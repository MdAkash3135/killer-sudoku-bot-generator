// Live progress + notifications over Django Channels (ws/books/).
// If the WebSocket is down, falls back to polling /books/<id>/status/ so the
// page keeps working; it reconnects with backoff.
(function () {
  "use strict";

  const live = document.getElementById("live-indicator");
  const toasts = document.getElementById("toasts");
  const known = new Map(); // book id -> last status seen (to detect "just finished")
  let socket = null;
  let retry = 0;
  let pollTimer = null;

  function setLive(state, text) {
    live.classList.remove("on", "off");
    if (state) live.classList.add(state);
    live.querySelector("span").textContent = text;
  }

  // ---------------------------------------------------------------- rendering
  function renderBook(book) {
    document.querySelectorAll(`.progress[data-book-id="${book.id}"]`).forEach((el) => {
      el.dataset.status = book.status;
      el.dataset.finished = book.finished ? "1" : "0";
      el.querySelector(".bar i").style.width = book.percent + "%";
      el.querySelector(".bar").setAttribute("aria-valuenow", book.percent);
      const badge = el.querySelector(".js-status");
      badge.textContent = book.status_label;
      badge.className = `badge badge-${book.status} js-status`;
      el.querySelector(".js-count").textContent = `${book.progress} / ${book.quantity} puzzles`;
      el.querySelector(".js-percent").textContent = book.percent + "%";

      const scope = el.closest(".book-row, [data-detail-book]");
      if (!scope) return;
      scope.querySelectorAll(".js-download, .js-view").forEach((a) => (a.hidden = !book.pdf_url));
      document.querySelectorAll(`.js-delete[data-book-id="${book.id}"]`).forEach((f) => (f.dataset.finished = book.finished ? "1" : "0"));
      const err = scope.querySelector(".js-error");
      if (err) {
        err.hidden = !book.error;
        err.querySelector(".js-error-text").textContent = book.error;
      }
    });
  }

  function addPuzzleRow(bookId, puzzle) {
    const detail = document.querySelector(`[data-detail-book="${bookId}"]`);
    const tbody = document.getElementById("puzzle-rows");
    if (!detail || !tbody || !puzzle) return;
    if (tbody.querySelector(`tr[data-number="${puzzle.number}"]`)) return;
    tbody.querySelector(".js-empty")?.remove();
    const url = tbody.dataset.jsonUrl.replace(/\/0\.json$/, `/${puzzle.number}.json`);
    const tr = document.createElement("tr");
    tr.dataset.number = puzzle.number;
    tr.className = "fresh";
    tr.innerHTML =
      `<td>${puzzle.number}</td><td><code>${puzzle.seed}</code></td><td>${puzzle.cages}</td>` +
      `<td>${puzzle.score}</td><td><span class="ok">✓ verified</span></td>` +
      `<td><a href="${url}" target="_blank" rel="noopener">JSON</a></td>`;
    // puzzles finish in parallel, so keep the table sorted by number
    const after = [...tbody.querySelectorAll("tr[data-number]")].find((row) => Number(row.dataset.number) > puzzle.number);
    tbody.insertBefore(tr, after || null);
  }

  // Puzzles finished between page render and WebSocket connect are not in any
  // message we receive, so when the table is behind the progress count, fetch them.
  let syncTimer = null;
  function syncPuzzles(book) {
    const tbody = document.getElementById("puzzle-rows");
    if (!tbody || !document.querySelector(`[data-detail-book="${book.id}"]`)) return;
    if (tbody.querySelectorAll("tr[data-number]").length >= book.progress) return;
    clearTimeout(syncTimer);
    syncTimer = setTimeout(async () => {
      try {
        const res = await fetch(`/books/${book.id}/status/?puzzles=1`);
        if (res.ok) (await res.json()).puzzles.forEach((p) => addPuzzleRow(book.id, p));
      } catch (_) { /* next update will try again */ }
    }, 400);
  }

  function toast(book) {
    const el = document.createElement("div");
    const failed = book.status === "failed";
    el.className = "toast" + (failed ? " failed" : "");
    const title = document.createElement("b");
    title.textContent = failed ? "Book failed" : "Book ready";
    const text = document.createElement("div");
    text.textContent = book.title + " ";
    const link = document.createElement("a");
    link.href = failed ? book.detail_url : book.pdf_url + "?download=1";
    link.textContent = failed ? "Details" : "Download PDF";
    text.appendChild(link);
    el.append(title, text);
    toasts.appendChild(el);
    setTimeout(() => el.remove(), 9000);
  }

  function handleBook(book, puzzle, fromSnapshot) {
    const before = known.get(book.id);
    known.set(book.id, book.status);
    renderBook(book);
    addPuzzleRow(book.id, puzzle);
    syncPuzzles(book);
    const justFinished = before && before !== book.status && book.finished;
    if (justFinished && !fromSnapshot) toast(book);
    // a newer book was created elsewhere (another tab/user): refresh the list once
    const onList = document.querySelector(".book-list, .empty");
    if (onList && !before && book.id > newestId) {
      newestId = book.id;
      setTimeout(() => location.reload(), 300);
    }
  }

  // A book was deleted (here or in another tab): drop it from the page.
  function removeBook(id) {
    known.delete(id);
    if (document.querySelector(`[data-detail-book="${id}"]`)) {
      location.href = "/"; // we are looking at the deleted book
      return;
    }
    document.querySelectorAll(`.progress[data-book-id="${id}"]`).forEach((el) => el.closest(".book-row")?.remove());
    const list = document.querySelector(".book-list");
    if (list && !list.children.length) location.reload(); // show the "no books yet" message
  }

  // Ask before deleting; the wording depends on whether the book is still running.
  document.addEventListener("submit", (ev) => {
    const form = ev.target.closest(".js-delete");
    if (!form) return;
    const text = form.dataset.finished === "1" ? form.dataset.confirmDone : form.dataset.confirmRunning;
    if (!confirm(text)) ev.preventDefault();
  });

  // seed "known" from the server-rendered page
  document.querySelectorAll(".progress[data-book-id]").forEach((el) => known.set(Number(el.dataset.bookId), el.dataset.status));
  let newestId = Math.max(0, ...known.keys());

  // ---------------------------------------------------------------- WebSocket
  function connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    socket = new WebSocket(`${proto}://${location.host}${document.body.dataset.wsUrl}`);

    socket.onopen = () => {
      retry = 0;
      stopPolling();
      setLive("on", "live");
    };
    socket.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.type === "snapshot") msg.books.forEach((b) => handleBook(b, null, true));
      else if (msg.type === "update") handleBook(msg.book, msg.puzzle, false);
      else if (msg.type === "deleted") removeBook(msg.id);
    };
    socket.onclose = () => {
      setLive("off", "offline · polling");
      startPolling();
      const delay = Math.min(30000, 1000 * 2 ** retry++);
      setTimeout(connect, delay);
    };
  }

  // ------------------------------------------------------------- HTTP fallback
  function startPolling() {
    if (pollTimer) return;
    pollTimer = setInterval(async () => {
      const ids = [...document.querySelectorAll('.progress[data-finished="0"]')].map((el) => el.dataset.bookId);
      for (const id of new Set(ids)) {
        try {
          const res = await fetch(`/books/${id}/status/`, { headers: { Accept: "application/json" } });
          if (res.ok) handleBook(await res.json(), null, false);
        } catch (_) { /* server unreachable; try again next tick */ }
      }
    }, 2000);
  }
  function stopPolling() {
    clearInterval(pollTimer);
    pollTimer = null;
  }

  connect();
})();
