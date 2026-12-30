// Claude shows its searches on the page, folded under each answer. Unfold and read them.
(() => {
  const SEARCHED = /^searched the web$/i;
  const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const clean = (text) => (text || "").replace(/\s+/g, " ").trim();
  const articles = () => [...document.querySelectorAll('article, [role="article"]')];
  const place = (node) => {
    const match = /(\d+) of (\d+)/.exec(node.getAttribute("aria-label") || "");
    return match ? { number: Number(match[1]), total: Number(match[2]) } : null;
  };

  function unfold(article) {
    let clicked = 0;
    for (const button of article.querySelectorAll("button")) {
      const label = clean(button.getAttribute("aria-label") || button.textContent);
      // "Used 3 tools, searched the web" is a folded group. "Searched the web cats" is one search.
      const group = /searched the web/i.test(label) && !/^searched the web\s+\S/i.test(label);
      if (group && !button.dataset.fanoutOpened) {
        button.dataset.fanoutOpened = "1";
        if (button.getAttribute("aria-expanded") !== "true") {
          button.click();
          clicked += 1;
        }
      }
    }
    return clicked;
  }

  // A search row is the words "Searched the web" and, next to them, the search itself. Longer
  // rows also carry both in the label of a button.
  function queries(article) {
    const found = new Set();
    for (const node of article.querySelectorAll("*")) {
      if (node.tagName === "BUTTON") {
        const label = clean(node.getAttribute("aria-label"));
        const match = /^searched the web\s+(\S.*)$/i.exec(label);
        if (match) found.add(match[1]);
        continue;
      }
      if (node.children.length || !SEARCHED.test(clean(node.textContent))) continue;
      const next = node.nextElementSibling;
      const text = next && next.tagName !== "BUTTON" ? clean(next.textContent) : "";
      if (text && !/^searched the web/i.test(text) && text.length <= 400) found.add(text);
    }
    return [...found];
  }

  function row(article) {
    const heading = clean(article.querySelector("h1,h2,h3")?.textContent);
    const answer = /^claude (responded|said)/i.test(heading);
    if (answer) {
      const sources = [...article.querySelectorAll('a[href^="http"]')]
        .filter((link) => new URL(link.href).host !== location.host)
        .map((link) => ({ url: link.href, title: clean(link.textContent) }));
      return { role: "assistant", queries: queries(article), sources };
    }
    const copy = article.cloneNode(true);
    copy.querySelectorAll("h1,h2,h3,button,time").forEach((node) => node.remove());
    return { role: "user", text: clean(copy.textContent) || heading.replace(/^.*? said: /, "") };
  }

  function scroller() {
    let node = articles()[0];
    while (node && node !== document.body) {
      if (node.scrollHeight > node.clientHeight + 50 && /auto|scroll/.test(getComputedStyle(node).overflowY)) {
        return node;
      }
      node = node.parentElement;
    }
    return document.scrollingElement;
  }

  async function run() {
    for (let wait = 0; wait < 60 && !articles().length; wait += 1) await pause(500);
    if (!articles().length) return;
    await pause(1200);
    const rows = new Map();
    let expected = 0;
    const box = scroller();
    box.scrollTop = 0;
    // Long chats draw only the messages near the screen, so walk down in steps.
    for (let step = 0; step < 80; step += 1) {
      await pause(350);
      let clicked = 0;
      for (const article of articles()) clicked += unfold(article);
      if (clicked) await pause(700);
      articles().forEach((article, index) => {
        const where = place(article);
        const key = where ? where.number : index + 1;
        expected = Math.max(expected, where ? where.total : 0);
        const now = row(article);
        const before = rows.get(key);
        if (!before || (now.queries || []).length >= (before.queries || []).length) rows.set(key, now);
      });
      const atEnd = box.scrollTop + box.clientHeight >= box.scrollHeight - 5;
      if (atEnd || (expected && rows.size >= expected && !clicked)) break;
      box.scrollTop += box.clientHeight * 0.8;
    }
    const ordered = [...rows.entries()].sort((a, b) => a[0] - b[0]).map((entry) => entry[1]);
    chrome.runtime
      .sendMessage({
        type: "captured",
        data: { title: document.title.replace(/ - Claude$/, ""), expected, rows: ordered },
      })
      .catch(() => {});
  }
  run();
})();
