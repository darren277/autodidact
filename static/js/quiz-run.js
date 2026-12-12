// Quiz run page. Adapted from the flashcards app's client.
// The server holds the run (lib/quiz/runs.py); this page shows the current card,
// posts answers, and renders results and the end-of-deck summary.
(() => {
  "use strict";

  const root = document.getElementById("quiz");
  const { mode, cardUrl, answerUrl } = root.dataset;
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content;

  const el = {
    card: document.getElementById("card"),
    question: document.getElementById("question"),
    options: document.getElementById("options"),
    result: document.getElementById("result"),
    submitMulti: document.getElementById("submit-multi"),
    textboxForm: document.getElementById("textbox-form"),
    answerInput: document.getElementById("answer"),
    hint: document.getElementById("hint"),
    summary: document.getElementById("summary"),
  };

  let current = null;  // card on screen
  let busy = false;    // ignore input while a request is in flight
  let shownAt = 0;     // when the card appeared, for response time

  async function request(url, options = {}) {
    const headers = { "Content-Type": "application/json" };
    if (csrf) headers["X-CSRFToken"] = csrf;
    const res = await fetch(url, { headers, ...options });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Object.assign(new Error(data.error || res.statusText), { data });
    return data;
  }

  async function submit(answer) {
    if (busy || !current) return;
    busy = true;
    try {
      const response_ms = Math.round(performance.now() - shownAt);
      render(await request(answerUrl, { method: "POST", body: JSON.stringify({ answer, response_ms }) }));
    } catch (err) {
      showError(err);
    } finally {
      busy = false;
    }
  }

  // --- rendering ------------------------------------------------------------

  function render({ result, card, done, stats, summary }) {
    if (result) renderResult(result);
    if (stats) updateStats(stats);
    current = card;
    if (done) return renderDone(summary);
    renderCard(card);
  }

  function renderCard(card) {
    el.question.textContent = card.question;
    el.options.replaceChildren();
    el.submitMulti.hidden = !(card.options && card.multi);
    el.hint.hidden = !card.multi;
    el.hint.textContent = card.multi ? "Select every correct answer, then submit." : "";

    for (const { key, text } of card.options || []) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "quiz-option";
      btn.dataset.key = key;
      const k = document.createElement("span");
      k.className = "quiz-key";
      k.textContent = key;
      btn.append(k, text);
      btn.addEventListener("click", () => card.multi ? btn.classList.toggle("selected") : submit(key));
      el.options.append(btn);
    }
    if (el.answerInput) {
      el.answerInput.value = "";
      el.answerInput.focus();
    }
    shownAt = performance.now();
  }

  function renderResult(r) {
    const box = document.createElement("div");
    box.className = `quiz-message ${r.correct ? "ok" : "miss"}`;
    const head = document.createElement("strong");
    head.textContent = r.correct ? "Correct!" : `Not quite. The answer is: ${r.correct_text}`;
    box.append(head);
    if (!r.correct) {
      const q = document.createElement("div");
      q.className = "quiz-small";
      q.textContent = `Question: ${r.question}`;
      box.append(q);
    }
    if (r.explanation) {
      const ex = document.createElement("div");
      ex.className = "quiz-small";
      ex.textContent = r.explanation;
      box.append(ex);
    }
    el.result.replaceChildren(box);
  }

  function renderDone(summary) {
    el.card.hidden = true;
    el.summary.hidden = false;
    if (!summary) return;
    const pct = summary.accuracy == null ? 0 : Math.round(summary.accuracy * 100);
    document.getElementById("score").textContent =
      `${summary.correct} of ${summary.answers} answers correct (${pct}%).`;
    const missed = document.getElementById("missed");
    missed.replaceChildren();
    if (summary.missed.length) {
      const h = document.createElement("h3");
      h.textContent = "Worth another look";
      const list = document.createElement("ul");
      list.className = "quiz-missed";
      for (const m of summary.missed) {
        const li = document.createElement("li");
        const q = document.createElement("div");
        q.textContent = m.question;
        const a = document.createElement("div");
        a.className = "quiz-small";
        a.textContent = `Answer: ${m.answer}` + (m.explanation ? ` (${m.explanation})` : "");
        li.append(q, a);
        list.append(li);
      }
      missed.append(h, list);
    }
  }

  function showError(err) {
    const box = document.createElement("div");
    box.className = "quiz-message miss";
    box.textContent = err.message || "Something went wrong.";
    if (err.data?.expired) {
      el.card.hidden = true;
      const link = document.createElement("a");
      link.href = "/quizzes";
      link.textContent = " Back to quizzes";
      box.append(link);
    }
    el.result.replaceChildren(box);
  }

  function updateStats(stats) {
    for (const cell of root.querySelectorAll("[data-stat]")) cell.textContent = stats[cell.dataset.stat];
    document.getElementById("completion-bar").style.width = `${Math.round((stats.completion || 0) * 100)}%`;
  }

  // --- input ----------------------------------------------------------------

  el.submitMulti.addEventListener("click", () => {
    const keys = [...el.options.querySelectorAll(".selected")].map(b => b.dataset.key);
    if (keys.length) submit(keys);
  });

  el.textboxForm?.addEventListener("submit", e => {
    e.preventDefault();
    const value = el.answerInput.value.trim();
    if (value) submit(value);
  });

  // Keyboard: press an option's letter to pick it; Enter submits a multi-answer card.
  document.addEventListener("keydown", e => {
    if (!current?.options || e.target.matches("input, textarea") || e.ctrlKey || e.metaKey || e.altKey) return;
    const btn = el.options.querySelector(`[data-key="${e.key.toUpperCase()}"]`);
    if (btn) btn.click();
    else if (e.key === "Enter" && current.multi) el.submitMulti.click();
  });

  request(cardUrl).then(render).catch(showError);
})();
