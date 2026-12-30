// Runs inside the opened chat tab. Watches for the one response that holds the chat itself.
// It never reads headers, cookies or tokens, and it ignores every other request.
(() => {
  const CHAT = [
    /^https:\/\/chatgpt\.com\/backend-api\/conversations?\/[0-9a-f-]{30,}(\?|$)/,
    /^https:\/\/www\.perplexity\.ai\/rest\/thread\/[^/?]+(\?|$)/,
    /^https:\/\/grok\.com\/rest\/app-chat\/share_links\/[^/?]+(\?|$)/,
    /^https:\/\/grok\.com\/rest\/app-chat\/conversations\/[^/?]+\/(responses|load-responses)(\?|$)/,
    /^https:\/\/chat\.deepseek\.com\/api\/v0\/share\/content(\?|$)/,
    /^https:\/\/chat\.deepseek\.com\/api\/v0\/chat\/history_messages(\?|$)/,
  ];
  const absolute = (url) => {
    try {
      return new URL(url, location.href).href;
    } catch {
      return "";
    }
  };
  const isChat = (url) => CHAT.some((pattern) => pattern.test(url));
  const hasMessages = (data) =>
    [data?.messages, data?.entries, data?.responses, data?.data?.biz_data?.messages,
      data?.data?.biz_data?.chat_messages].some((list) => Array.isArray(list) && list.length) ||
    Boolean(data?.mapping);
  const send = (chat) => {
    if (hasMessages(chat)) window.postMessage({ from: "fanout-capture", chat }, location.origin);
  };

  const originalFetch = window.fetch;
  window.fetch = async function (...args) {
    const response = await originalFetch.apply(this, args);
    const url = absolute(args[0]?.url || args[0]);
    if (isChat(url) && response.ok) {
      const copy = response.clone();
      (async () => {
        let chat = await copy.json();
        // ChatGPT sends long chats in parts of 10 turns. Repeat its own request for up to 100.
        if (/num_turns=\d+/.test(url) && chat.page_info?.has_previous_page) {
          const longer = url.replace(/num_turns=\d+/, "num_turns=100");
          const request = args[0] instanceof Request ? new Request(longer, args[0]) : longer;
          const whole = await originalFetch.call(this, request, args[1]).catch(() => null);
          if (whole?.ok) chat = await whole.json();
        }
        send(chat);
      })().catch(() => {});
    }
    return response;
  };

  const open = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) {
    if (isChat(absolute(url))) {
      this.addEventListener("load", () => {
        try {
          send(this.responseType === "json" ? this.response : JSON.parse(this.responseText));
        } catch {
          // Not the chat data.
        }
      });
    }
    return open.call(this, method, url, ...rest);
  };
})();
