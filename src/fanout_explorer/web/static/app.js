"use strict";

const $ = (id) => document.getElementById(id);
const NAMES = {};
const STATUS = { answered: "Answered", weak: "Weak", missing: "Missing", language: "Other language" };
const state = { chats: [], current: -1, addon: false, waiting: null, platforms: [] };

function make(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}
const plural = (count, word, many = word + "s") => `${count} ${count === 1 ? word : many}`;

async function post(path, body) {
  const answer = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (answer.ok) return answer;
  const problem = await answer.json().catch(() => ({}));
  throw new Error(typeof problem.detail === "string" ? problem.detail : "Something went wrong. Try again.");
}

function say(text, bad = false, where = "status") {
  $(where).textContent = text;
  $(where).classList.toggle("bad", bad);
}

/* The add-on */
function askAddon(platform, url) {
  return new Promise((resolve, reject) => {
    const id = String(Date.now());
    state.waiting = { id, resolve, reject };
    window.postMessage({ from: "fanout-page", type: "read", id, platform, url }, location.origin);
  });
}

window.addEventListener("message", (event) => {
  if (event.source !== window || event.origin !== location.origin) return;
  const data = event.data;
  if (!data || data.from !== "fanout-addon") return;
  if (data.type === "ready") {
    state.addon = data.version || "old";
    showAddon();
  } else if (data.type === "result" && state.waiting && state.waiting.id === data.id) {
    const { resolve, reject } = state.waiting;
    state.waiting = null;
    if (data.error) reject(new Error(data.error));
    else resolve(data.data);
  }
});

function older(version, needed) {
  const [a, b] = [version, needed].map((text) => text.split(".").map((part) => Number(part) || 0));
  for (let place = 0; place < 3; place += 1) {
    if ((a[place] || 0) !== (b[place] || 0)) return (a[place] || 0) < (b[place] || 0);
  }
  return false;
}

function showAddon() {
  if (!state.addon || !state.version) return;
  state.stale = older(state.addon, state.needed);
  $("addon-state").classList.toggle("on", !state.stale);
  $("addon-state").lastElementChild.textContent = state.stale ? "Reload the add-on" : "Add-on ready";
}

/* Input */
function platformOf(link) {
  try {
    const host = new URL(/^https?:/i.test(link) ? link : "https://" + link).hostname;
    return state.platforms.find((item) => item.hosts.includes(host));
  } catch {
    return undefined;
  }
}

$("link").addEventListener("input", () => {
  const found = platformOf($("link").value.trim());
  $("platform").value = found ? found.key : "";
  say(found && !found.readable ? found.hint : "", Boolean(found && !found.readable));
});

$("ask").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("go").disabled = true;
  try {
    const target = await (await post("/api/link", { link: $("link").value, platform: $("platform").value })).json();
    $("platform").value = target.platform;
    if (!state.addon) {
      say("The Chrome add-on is needed to open this chat. Add it once, then try again.", true);
      $("setup").showModal();
      return;
    }
    say(`Opening the chat in ${target.name}. The tab closes by itself.`);
    const data = await askAddon(target.platform, target.url);
    const chat = await (await post("/api/read", { platform: target.platform, url: target.url, data })).json();
    say("");
    keep(chat);
  } catch (error) {
    say(error.message, true);
  } finally {
    $("go").disabled = false;
  }
});

$("paste").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const body = { text: $("p-text").value, question: $("p-question").value, platform: "" };
    const chat = await (await post("/api/paste", body)).json();
    say("");
    $("manual").open = false;
    keep(chat);
  } catch (error) {
    say(error.message, true);
  }
});

/* Results */
function keep(chat) {
  const old = state.chats.findIndex((item) => item.chat.url && item.chat.url === chat.url);
  if (old >= 0) state.chats.splice(old, 1);
  state.chats.push({ chat, pages: [], picked: null });
  open(state.chats.length - 1);
}

function open(index) {
  state.current = index;
  $("chats").replaceChildren(
    ...state.chats.map((item, place) => {
      const button = make("button", { type: "button", onclick: () => open(place) },
        make("b", { textContent: NAMES[item.chat.platform] || "Pasted" }), item.chat.title || "Untitled chat");
      button.setAttribute("aria-current", String(place === index));
      return button;
    }),
  );
  $("chats").hidden = state.chats.length < 2;
  const { chat } = state.chats[index];
  const silent = chat.messages.filter((message) => !message.searches.length).length;
  $("title").textContent = chat.title || "Untitled chat";
  $("facts").textContent = [
    NAMES[chat.platform] || "Pasted",
    plural(chat.messages.length, "message"),
    plural(chat.total, "sub-query", "sub-queries"),
    silent ? `${plural(silent, "message")} without a search` : "",
  ].filter(Boolean).join(", ");
  $("warnings").replaceChildren(...chat.warnings.map((text) => make("p", { className: "warning", textContent: text })));
  if (chat.details) {
    $("warnings").append(make("details", { className: "seen" },
      make("summary", { textContent: "What the add-on saw (for a bug report)" }), make("pre", { textContent: chat.details })));
  }
  $("messages").replaceChildren(...chat.messages.map(drawMessage));
  $("result").hidden = false;
  drawFound(chat);
  drawPages();
}

// A Latin word must match whole, so "car" is not marked inside "scary".
function wordAt(text, word) {
  if (!/^[A-Za-z0-9'.]+$/.test(word)) return text.indexOf(word);
  const hit = new RegExp(`(?<![A-Za-z0-9])${word.replaceAll(".", "\\.")}(?![A-Za-z0-9])`).exec(text);
  return hit ? hit.index : -1;
}

function highlight(query) {
  const nodes = [];
  let rest = query.text;
  for (const word of query.added) {
    const at = wordAt(rest, word);
    if (at < 0) continue;
    nodes.push(rest.slice(0, at), make("mark", { textContent: word }));
    rest = rest.slice(at + word.length);
  }
  nodes.push(rest);
  return make("q", {}, ...nodes);
}

function drawMessage(message) {
  const asked = make("div", { className: "asked" },
    make("small", { textContent: `Message ${message.number}` }),
    make("span", { textContent: message.text || "(no text)" }));
  if (!message.searches.length) {
    return make("article", { className: "message" }, asked,
      make("p", { className: "none", textContent: message.silent }));
  }
  const rounds = new Set(message.searches.map((query) => query.step)).size > 1;
  const agents = new Set(message.searches.map((query) => query.agent)).size > 1;
  let last = "";
  const items = message.searches.map((query) => {
    const place = [agents ? query.agent : "", rounds ? `Round ${query.step}` : ""].filter(Boolean).join(", ");
    const label = place && place !== last ? make("div", { className: "round", textContent: place }) : null;
    last = place;
    const tags = [...query.tags, ...(query.where === "X" ? ["searched X"] : [])];
    return make("li", {}, label, highlight(query),
      tags.length ? make("span", { className: "tags" }, ...tags.map((tag) => make("span", { textContent: tag }))) : null);
  });
  return make("article", { className: "message fans" }, asked, make("ol", { className: "fan" }, ...items));
}

/* Pages the chatbot found */
const RANK = { cited: 2, opened: 1, found: 0 };
const LABEL = { cited: "Cited", opened: "Opened", found: "Found" };
const FIRST = 10;

function drawFound(chat) {
  const all = chat.messages.flatMap((message) => message.sources);
  const sites = new Map();
  // Count a page once, even when several messages found it.
  for (const page of new Map(all.map((item) => [item.url, item])).values()) {
    sites.set(page.site, (sites.get(page.site) || 0) + 1);
  }
  const top = [...sites].sort((a, b) => b[1] - a[1]).filter((entry) => entry[1] > 1).slice(0, 5);
  $("sites").textContent = top.length ? `Sites with the most pages: ${top.map(([site, count]) => `${site} (${count})`).join(", ")}` : "";
  $("save-pages").hidden = !all.length;
  $("found-list").replaceChildren(...chat.messages.map(drawFoundMessage));
}

function drawFoundMessage(message) {
  const pages = [...message.sources].sort((a, b) => RANK[b.status] - RANK[a.status]);
  const count = (status) => pages.filter((page) => page.status === status).length;
  const asked = make("div", { className: "asked" },
    make("small", { textContent: `Message ${message.number}` }),
    make("span", { textContent: message.text || "(no text)" }));
  if (!pages.length) {
    const why = message.searches.length ? "The chat does not list the pages for this message." : "No pages. The chatbot did not search here.";
    return make("article", { className: "message" }, asked, make("p", { className: "none", textContent: why }));
  }
  const facts = [plural(pages.length, "page"), count("cited") ? `${count("cited")} cited` : "", count("opened") ? `${count("opened")} opened but not cited` : ""];
  const list = make("ul", { className: "found" }, ...pages.slice(0, FIRST).map(drawFoundPage));
  const box = make("div", {}, make("p", { className: "round", textContent: facts.filter(Boolean).join(", ") }), list);
  if (pages.length > FIRST) {
    const more = make("button", { type: "button", className: "plain", textContent: `Show all ${pages.length} pages` });
    more.addEventListener("click", () => {
      list.append(...pages.slice(FIRST).map(drawFoundPage));
      more.remove();
    });
    box.append(more);
  }
  return make("article", { className: "message" }, asked, box);
}

function drawFoundPage(page) {
  const link = make("a", { textContent: page.title || page.url, title: page.url, target: "_blank", rel: "noopener noreferrer" });
  if (/^https?:\/\//i.test(page.url)) link.href = page.url;
  const check = make("button", { type: "button", className: "plain", textContent: "Check", title: "Check this page against the sub-queries" });
  check.addEventListener("click", () => {
    $("urls").value = page.url;
    $("tab-pages").click();
    $("check").requestSubmit();
  });
  const about = page.queries.length ? `Search: ${page.queries.join(" / ")}` : "";
  return make("li", {},
    make("span", { className: `badge ${page.status}`, textContent: LABEL[page.status] }),
    make("div", {}, link, make("small", { textContent: page.site }), about ? make("small", { className: "led", textContent: about }) : null),
    check);
}

const TABS = ["queries", "found", "pages"];
for (const name of TABS) {
  $("tab-" + name).addEventListener("click", () => {
    for (const other of TABS) {
      $("tab-" + other).setAttribute("aria-selected", String(other === name));
      $(other).hidden = other !== name;
    }
  });
}

/* Page check */
$("check").addEventListener("submit", async (event) => {
  event.preventDefault();
  const item = state.chats[state.current];
  $("check-go").disabled = true;
  say("Reading the pages.", false, "check-status");
  try {
    const queries = [...new Set(item.chat.messages.flatMap((m) => m.searches.map((q) => q.text)))];
    const sources = item.chat.messages.flatMap((m) => m.sources.map((s) => s.url));
    const urls = $("urls").value.split(/\s+/).filter(Boolean);
    const { pages } = await (await post("/api/pages", { urls, queries, sources })).json();
    item.pages = pages.filter((page) => !page.error);
    const failed = pages.filter((page) => page.error).map((page) => `${page.url}: ${page.error}`);
    const notes = item.pages.filter((page) => page.note).map((page) => `${page.url}: ${page.note}`);
    say([...failed, ...notes].join("\n"), failed.length > 0, "check-status");
    const worst = item.pages[0] && item.pages[0].matches.find((match) => match.status === "missing");
    item.picked = item.pages.length ? { page: 0, query: (worst || item.pages[0].matches[0]).query } : null;
    drawPages();
  } catch (error) {
    say(error.message, true, "check-status");
  } finally {
    $("check-go").disabled = false;
  }
});

function drawPages() {
  const item = state.chats[state.current];
  $("grid").hidden = $("key").hidden = !item.pages.length;
  if (!item.pages.length) return;
  const name = NAMES[item.chat.platform] || "The chatbot";
  const head = make("tr", {}, make("th", { textContent: "" }));
  for (const page of item.pages) {
    const seen = { page: `${name} was shown this page`, site: `${name} was shown another page of this site` }[page.seen];
    head.append(make("th", {}, make("strong", { textContent: `${page.score}%` }),
      page.title || page.url,
      make("small", { textContent: `${page.answered} of ${page.matches.length} answered` }), seen ? make("small", { textContent: seen }) : null));
  }
  const rows = [head];
  for (const message of item.chat.messages) {
    if (!message.searches.length) continue;
    const label = make("td", { textContent: `${message.number}. ${message.text.slice(0, 90)}` });
    label.colSpan = item.pages.length + 1;
    rows.push(make("tr", { className: "group" }, label));
    for (const query of message.searches) {
      const row = make("tr", {}, make("td", { textContent: query.text }));
      item.pages.forEach((page, index) => {
        const match = page.matches.find((entry) => entry.query === query.text);
        const button = make("button", {
          type: "button", className: `cell ${match.status}`, textContent: STATUS[match.status],
          onclick: () => { item.picked = { page: index, query: query.text }; drawPages(); },
        });
        const picked = item.picked && item.picked.page === index && item.picked.query === query.text;
        button.setAttribute("aria-pressed", String(Boolean(picked)));
        row.append(make("td", {}, button));
      });
      rows.push(row);
    }
  }
  $("heat").replaceChildren(...rows);
  drawDetail(item);
}

function drawDetail(item) {
  if (!item.picked) return $("detail").replaceChildren();
  const page = item.pages[item.picked.page];
  const match = page.matches.find((entry) => entry.query === item.picked.query);
  const advice = {
    answered: "This page already covers it. Keep the answer near the top of its section.",
    weak: "The page touches this. Add one short, direct answer that uses the missing words.",
    missing: "Add a section about this, with the answer in its first sentence.",
    language: "A page in this language could be found for this search. This one probably cannot.",
  }[match.status];
  const parts = [make("h2", { textContent: match.query }),
    make("p", { textContent: `${STATUS[match.status]}. ${match.note || ""}` })];
  if (match.absent.length) {
    parts.push(make("h3", { textContent: "Words this page does not cover" }),
      make("p", { className: "out", textContent: match.absent.join(", ") }));
  }
  if (match.found.length) {
    parts.push(make("h3", { textContent: "Words found" }), make("p", { className: "in", textContent: match.found.join(", ") }));
  }
  if (match.passage && match.found.length) {
    parts.push(make("h3", { textContent: match.heading ? `Closest passage, under "${match.heading}"` : "Closest passage" }),
      make("p", { textContent: match.passage + (match.passage.length >= 400 ? "..." : "") }));
  }
  parts.push(make("h3", { textContent: "What to do" }), make("p", { textContent: advice }));
  $("detail").replaceChildren(...parts);
}

/* Help bubbles: point, focus or tap */
const bubble = $("bubble");
function showTip(button) {
  bubble.textContent = button.dataset.tip;
  bubble.hidden = false;
  const at = button.getBoundingClientRect();
  const left = Math.min(at.left - 12, innerWidth - bubble.offsetWidth - 12);
  const below = at.bottom + 8 + bubble.offsetHeight < innerHeight;
  bubble.style.left = `${Math.max(12, left)}px`;
  bubble.style.top = `${below ? at.bottom + 8 : at.top - bubble.offsetHeight - 8}px`;
}
const hideTip = () => { bubble.hidden = true; };
document.querySelectorAll(".tip").forEach((button) => {
  for (const type of ["mouseenter", "focus", "click"]) button.addEventListener(type, () => showTip(button));
  for (const type of ["mouseleave", "blur"]) button.addEventListener(type, hideTip);
});
addEventListener("scroll", hideTip, true);
addEventListener("keydown", (event) => { if (event.key === "Escape") hideTip(); });

/* Save, dialogs, start */
document.querySelectorAll("[data-save]").forEach((button) => {
  button.addEventListener("click", async () => {
    const item = state.chats[state.current];
    try {
      const file = await (await post(`/api/export/${button.dataset.save}`, { chat: item.chat, pages: item.pages })).blob();
      const link = make("a", { href: URL.createObjectURL(file), download: button.dataset.save === "pages" ? "pages-found.csv" : `sub-queries.${button.dataset.save}` });
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch (error) {
      say(error.message, true);
    }
  });
});
$("help-open").addEventListener("click", () => $("help").showModal());
$("addon-state").addEventListener("click", () => {
  const tried = sessionStorage.getItem("addon-reload") === state.version;
  if (state.stale && !tried && !older(state.addon, "0.3.1")) {
    sessionStorage.setItem("addon-reload", state.version); // once only, never in a loop
    // The add-on can reload itself from its folder. Then this page needs a fresh start too.
    window.postMessage({ from: "fanout-page", type: "reload" }, location.origin);
    setTimeout(() => location.reload(), 1500);
  } else if (!state.addon || state.stale) $("setup").showModal();
});
document.querySelectorAll("[data-close]").forEach((button) => {
  button.addEventListener("click", () => button.closest("dialog").close());
});
$("copy-path").addEventListener("click", async () => {
  await navigator.clipboard.writeText($("addon-path").textContent);
  $("copy-path").textContent = "Copied";
});

(async () => {
  const info = await (await fetch("/api/info")).json();
  state.platforms = info.platforms;
  state.version = info.version;
  state.needed = info.addon_needed || info.version;
  showAddon();
  $("addon-path").textContent = info.addon;
  for (const item of info.platforms) {
    NAMES[item.key] = item.name;
    $("platform").append(make("option", { value: item.key, textContent: item.name }));
  }
  window.postMessage({ from: "fanout-page", type: "hello" }, location.origin);
  setTimeout(() => {
    if (!state.addon) $("addon-state").lastElementChild.textContent = "Set up the add-on";
  }, 1200);
})();
