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

  const labelOf = (button) => clean(button.getAttribute("aria-label") || button.textContent);
  const isAnswer = (article) =>
    /^claude (responded|said)/i.test(clean(article.querySelector("h1,h2,h3")?.textContent));

  // The steps of an answer are folded. Their label is often a summary such as "Compared vacuums",
  // so open every folded part of the answer, but never a menu or a pop-up.
  function unfold(article) {
    if (!isAnswer(article)) return 0;
    let clicked = 0;
    for (const button of article.querySelectorAll("button")) {
      if (button.hasAttribute("aria-haspopup") || button.disabled) continue;
      const state = button.getAttribute("aria-expanded");
      const label = labelOf(button);
      // "Used 3 tools, searched the web" is a folded group. "Searched the web cats" is one search.
      const group = /searched the web/i.test(label) && !/^searched the web\s+\S/i.test(label);
      const tries = Number(button.dataset.fanoutTries || 0);
      // A click before the page is ready does nothing, so a part that stays folded is tried again.
      if (state === "false" ? tries < 3 : state === null && group && tries < 1) {
        button.dataset.fanoutTries = String(tries + 1);
        button.click();
        clicked += 1;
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
      let label = node;
      // The words can sit in wrappers of their own, with the search next to the outer one.
      while (!label.nextElementSibling && label.parentElement !== article &&
        SEARCHED.test(clean(label.parentElement?.textContent))) label = label.parentElement;
      const next = label.nextElementSibling;
      const text = next && next.tagName !== "BUTTON" ? clean(next.textContent) : "";
      if (text && !/^searched the web/i.test(text) && text.length <= 400) found.add(text);
    }
    return [...found];
  }

  function row(article) {
    const heading = clean(article.querySelector("h1,h2,h3")?.textContent);
    if (isAnswer(article)) {
      const sources = [...article.querySelectorAll('a[href^="http"]')]
        .filter((link) => new URL(link.href).host !== location.host)
        .map((link) => ({ url: link.href, title: clean(link.textContent) }));
      return { role: "assistant", queries: queries(article), sources };
    }
    const copy = article.cloneNode(true);
    copy.querySelectorAll("h1,h2,h3,button,time").forEach((node) => node.remove());
    return { role: "user", text: clean(copy.textContent) || heading.replace(/^.*? said: /, "") };
  }

  // When no search was found: the labels of the buttons, so that the reader can be repaired.
  function outline() {
    const lines = [];
    for (const article of articles().filter(isAnswer)) {
      for (const button of article.querySelectorAll("button")) {
        const state = button.getAttribute("aria-expanded");
        lines.push(`button "${labelOf(button).slice(0, 60)}" expanded=${state}`);
      }
      for (const node of article.querySelectorAll("*")) {
        const text = clean(node.textContent);
        if (node.children.length || !/search/i.test(text) || text.length > 60) continue;
        const near = clean(node.nextElementSibling?.tagName);
        lines.push(`${node.parentElement.tagName}>${node.tagName} "${text}" next=${near || "none"}`);
      }
    }
    return lines.slice(0, 60).join("\n");
  }

  // Claude draws the chat in stages. Wait until its text stops growing.
  async function settle() {
    let size = -1;
    for (let wait = 0, same = 0; wait < 40 && same < 4; wait += 1) {
      await pause(300);
      const now = articles().reduce((sum, article) => sum + article.textContent.length, 0);
      same = now === size ? same + 1 : 0;
      size = now;
    }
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
    await settle();
    const rows = new Map();
    let expected = 0;
    for (let pass = 0; pass < 2; pass += 1) {
      expected = Math.max(expected, await walk(rows));
      if ([...rows.values()].some((entry) => entry.queries?.length)) break;
      // Nothing found. The page may have been slow to react, so try all of it once more.
      await pause(3000);
      document.querySelectorAll("[data-fanout-tries]").forEach((node) => delete node.dataset.fanoutTries);
    }
    const ordered = [...rows.entries()].sort((a, b) => a[0] - b[0]).map((entry) => entry[1]);
    const found = ordered.some((entry) => entry.queries?.length);
    chrome.runtime
      .sendMessage({
        type: "captured",
        data: {
          title: document.title.replace(/ - Claude$/, ""),
          expected,
          rows: ordered,
          details: found ? "" : outline(),
        },
      })
      .catch(() => {});
  }

  async function walk(rows) {
    let expected = 0;
    const box = scroller();
    box.scrollTop = 0;
    // Long chats draw only the messages near the screen, so walk down in steps.
    for (let step = 0; step < 120; step += 1) {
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
      if (clicked) continue; // an opened part can hold more folded parts
      const atEnd = box.scrollTop + box.clientHeight >= box.scrollHeight - 5;
      if (atEnd || (expected && rows.size >= expected)) break;
      box.scrollTop += box.clientHeight * 0.8;
    }
    return expected;
  }
  run();
})();
