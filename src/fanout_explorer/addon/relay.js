// Carries the chat data from the page to the add-on.
window.addEventListener("message", (event) => {
  if (event.source !== window || event.origin !== location.origin) return;
  if (event.data && event.data.from === "fanout-capture") {
    chrome.runtime.sendMessage({ type: "captured", data: event.data.chat }).catch(() => {});
  }
});
