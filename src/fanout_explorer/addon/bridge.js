// Runs only on the local Fan-Out Explorer page. Passes a link to the add-on and the result back.
const PORT = "8322";

if (location.port === PORT) {
  const say = (message) => window.postMessage({ from: "fanout-addon", ...message }, location.origin);

  window.addEventListener("message", (event) => {
    if (event.source !== window || event.origin !== location.origin) return;
    const data = event.data;
    if (!data || data.from !== "fanout-page") return;
    if (data.type === "hello") {
      say({ type: "ready", version: chrome.runtime.getManifest().version });
    } else if (data.type === "reload") {
      chrome.runtime.sendMessage({ type: "reload" }).catch(() => {});
    } else if (data.type === "read") {
      chrome.runtime
        .sendMessage({ type: "read", platform: data.platform, url: data.url })
        .then((answer) => say({ type: "result", id: data.id, ...answer }))
        .catch((error) => say({ type: "result", id: data.id, error: String(error.message || error) }));
    }
  });
  say({ type: "ready", version: chrome.runtime.getManifest().version });
}
