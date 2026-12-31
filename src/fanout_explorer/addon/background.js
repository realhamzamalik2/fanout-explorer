// Opens the chosen chat in a new tab, waits for its data, closes the tab, returns the data.
// Nothing is read unless the local page asks for a specific link.
const SITES = {
  chatgpt: { matches: ["https://chatgpt.com/*"], script: "capture.js", world: "MAIN" },
  perplexity: {
    matches: ["https://www.perplexity.ai/*", "https://perplexity.ai/*"],
    script: "capture.js",
    world: "MAIN",
  },
  grok: { matches: ["https://grok.com/*"], script: "capture.js", world: "MAIN" },
  deepseek: { matches: ["https://chat.deepseek.com/*"], script: "capture.js", world: "MAIN" },
  claude: { matches: ["https://claude.ai/*"], script: "claude.js", world: "ISOLATED" },
};
const LIMIT_MS = 60000;
const RETRY_MS = 25000;
let job = null;

function allowed(platform, url) {
  const site = SITES[platform];
  if (!site) return false;
  try {
    const parsed = new URL(url);
    return (
      parsed.protocol === "https:" &&
      site.matches.some((pattern) => new URL(pattern.replace("*", "")).host === parsed.host)
    );
  } catch {
    return false;
  }
}

async function read(platform, url) {
  if (job) return { error: "Another chat is still being read. Wait a moment and try again." };
  if (platform === "chatgpt") url = url.replace("//chat.openai.com/", "//chatgpt.com/");
  if (!allowed(platform, url)) return { error: "The add-on cannot open this link." };

  const site = SITES[platform];
  const scripts = [
    {
      id: "fanout-reader",
      matches: site.matches,
      js: [site.script],
      world: site.world,
      runAt: site.world === "MAIN" ? "document_start" : "document_idle",
      persistAcrossSessions: false,
    },
  ];
  if (site.world === "MAIN") {
    scripts.push({
      id: "fanout-relay",
      matches: site.matches,
      js: ["relay.js"],
      runAt: "document_start",
      persistAcrossSessions: false,
    });
  }

  let finish;
  const done = new Promise((resolve) => (finish = resolve));
  job = { tabId: null, finish };
  let tab = null;
  let retry = 0;
  // Chrome puts an idle add-on to sleep after 30 seconds. A tiny call keeps it awake while waiting.
  const awake = setInterval(() => chrome.runtime.getPlatformInfo(), 20000);
  const timer = setTimeout(
    () =>
      finish({
        error:
          "No chat data arrived in 60 seconds. Open the link yourself: are you signed in, and does the chat load?",
      }),
    LIMIT_MS,
  );
  try {
    await chrome.scripting.unregisterContentScripts().catch(() => {});
    await chrome.scripting.registerContentScripts(scripts);
    // Claude folds its searches, so that tab must be visible for the page to draw them.
    tab = await chrome.tabs.create({ url, active: platform === "claude" });
    job.tabId = tab.id;
    // A site sometimes stalls on the first load. Load the chat once more before giving up.
    if (platform !== "claude") {
      retry = setTimeout(() => chrome.tabs.reload(tab.id).catch(() => {}), RETRY_MS);
    }
    return await done;
  } catch (error) {
    return { error: String(error.message || error) };
  } finally {
    clearTimeout(timer);
    clearTimeout(retry);
    clearInterval(awake);
    job = null;
    await chrome.scripting.unregisterContentScripts().catch(() => {});
    if (tab) chrome.tabs.remove(tab.id).catch(() => {});
  }
}

chrome.tabs.onRemoved.addListener((id) => {
  if (job && job.tabId === id) job.finish({ error: "The chat tab was closed before it was read. Try again." });
});

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  const local = /^http:\/\/(127\.0\.0\.1|localhost):8322\//.test(sender.url || "");
  if (message.type === "reload" && local) {
    chrome.runtime.reload(); // picks up new add-on files after an update
    return false;
  }
  if (message.type === "read") {
    if (!local) return false;
    const home = sender.tab && sender.tab.id;
    read(message.platform, message.url).then((answer) => {
      respond(answer);
      if (message.platform === "claude" && home) {
        chrome.tabs.update(home, { active: true }).catch(() => {});
      }
    });
    return true; // the answer comes later
  }
  if (message.type === "captured" && job && sender.tab && sender.tab.id === job.tabId) {
    job.finish({ data: message.data });
  }
  return false;
});
