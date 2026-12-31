# Fan-Out Explorer

[![CI](https://github.com/realhamzamalik2/fanout-explorer/actions/workflows/ci.yml/badge.svg)](https://github.com/realhamzamalik2/fanout-explorer/actions/workflows/ci.yml)

Paste the link of an AI chat and see the searches the chatbot really ran, message by message. Then check which of them your page answers. Free, no API key, and everything stays on your computer.

![One ChatGPT chat: each message fans out into its sub-queries, with the words the chatbot added in green](docs/sub-queries.png)

## Why it matters

When a chatbot searches the web, it does not search for your words. It writes its own searches, called sub-queries or "query fan-out", and cites pages it finds with them. If you only look at the main keyword, you cannot see what you are really competing for.

Many tools **guess** the sub-queries with an LLM. This one **reads** them from the chat.

| Question | Answer in the app |
| --- | --- |
| What did the chatbot search for? | Every sub-query, under the message that caused it |
| What did it add on its own? | Words you never typed are green: a year, a brand, another language |
| Did it search at all? | Messages without a search are marked |
| Which pages did it find? | Every page under its message, marked Cited, Opened or Found, with the sub-query that led to it when the chat says so |
| Does my page answer it? | Answered, Weak, Missing or Other language, with the words that are absent |
| Did the chatbot already see my site? | Shown when your page or site is among the sources it received |

## Where each chatbot keeps its sub-queries

Checked by hand on 30 December 2026.

| Chatbot | Link to paste | Where the searches are |
| --- | --- | --- |
| ChatGPT | Your chat (`/c/...`). Share links leave the searches out. | Chat data, `search_model_queries` |
| Claude | Chat or share link | On the page, under "Searched the web" |
| Perplexity | Chat or share link | Chat data, `queries_payload` |
| Grok | Chat or share link | Chat data, `toolUsageCard` |
| DeepSeek | Chat or share link | Chat data, `TOOL_SEARCH` |
| Gemini | Not supported | Not shown in the chat I tested |
| Google AI Mode | Not possible | Hidden |

## What one real chat showed

I asked ChatGPT four things about hiking near Seoul ([data](examples/chatgpt-seoul-hiking.json), [report](https://htmlpreview.github.io/?https://github.com/realhamzamalik2/fanout-explorer/blob/main/examples/report-seoul-hiking.html), [CSV](examples/sub-queries-seoul-hiking.csv)):

- 4 messages led to 5 sub-queries. One message had no search.
- I asked for "best hiking trails". ChatGPT added *winter, safety, duration, difficulty*. The chat was in late December.
- A question in Korean was searched only in Korean, so an English page could not answer it.
- An official guide to Seoul's best hiking trails scored Weak. It never mentions winter or safety.

![Page check: three public pages against five sub-queries](docs/page-check.png)

![Pages found: every page the chatbot found, under its message](docs/pages-found.png)

The pages are neutral public examples. I have no relationship with them.

## Quick start

Python 3.11 or newer, and Chrome. On Windows PowerShell:

```powershell
git clone https://github.com/realhamzamalik2/fanout-explorer
cd fanout-explorer
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .
fanout web
```

On macOS or Linux, use `python3 -m venv .venv` and `source .venv/bin/activate`.

Add the Chrome add-on once:

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and choose `src/fanout_explorer/addon` (`fanout addon` prints the full path).
3. Reload the app. The top right corner says **Add-on ready**.

After an update, press the round arrow on the add-on in `chrome://extensions`. The app tells you when the add-on is older than the app.

No add-on? Open **Paste by hand instead** and paste the searches, one per line. Point at any **?** in the app for help.

### Command line

```bash
fanout read chat.json -o sub-queries.csv
fanout read searches.txt --question "best hiking trails near Seoul"
fanout check chat.json --page https://example.com/guide https://example.com/faq -o report.html
```

## How it works

```mermaid
flowchart LR
  A[Chat link] --> B[Chrome add-on opens the chat<br>in your own browser]
  B --> C[Reader for that chatbot]
  C --> D[Sub-queries per message]
  D --> E[What the chatbot added]
  D --> G[Pages found, opened, cited]
  D --> F[Page check]
  H[Your page] --> F
```

- **The add-on** works only when you press the button. It opens that one link, copies the chat data the site itself loads, and closes the tab. It does not read passwords, cookies or other chats. The code is about 400 lines in [`addon/`](src/fanout_explorer/addon).
- **The readers** turn five different layouts into one simple shape.
- **The page check** splits a page into passages and looks for the sub-query's words, with English and Korean word forms. Long sub-queries may use up to three passages.

### How good is the page check?

It is an estimate, so I measured it on 2,803 checks from [SQuAD](https://github.com/rajpurkar/SQuAD-explorer) and [KorQuAD](https://korquad.github.io). Each search was scored on a full article, and again after removing the paragraphs that hold the answer.

| Method | Right | Missing answers taken for answered |
| --- | --- | --- |
| **Word match (used here)** | **82.2%** | **18.7%** |
| Embedding similarity of 0.80 or more | 59.3% | 93.2% |
| Word match and embeddings together | 83.6% | 17.7% |

"Answered" was right 89.6% of the time, "Missing" 83.3%. Korean did better (85.7%) than English (77.2%). The embedding model (`multilingual-e5-small`) needed a 135 MB download for 1.4 points, so I left it out. Run [`benchmarks/calibrate.py`](benchmarks/calibrate.py) to repeat this ([full results](benchmarks/results.txt)).

## Limits

- Chatbots change their pages without notice. When a reader stops working, paste by hand and open an issue.
- One chat is one sample. The same question can lead to other searches tomorrow, or for another person.
- **It runs on your computer only.** The app refuses requests from other websites, the page check refuses private network addresses, and there is no database or account.
- **A sub-query can reveal personal details.** Chatbots may add what they remember about you, such as your neighbourhood. Read the list before you share it.
- Not every chatbot says which pages it opened or cited. Grok and DeepSeek share the most, including the sub-query behind each page. Claude pages are all marked Found.
- Claude must be set to English, because its searches are read from the page. If none are found, the app says so and shows what the add-on saw.
- Chinese and Japanese sub-queries are read, but word matching is basic there.
- Covering a sub-query does not guarantee a citation.
- Use it for your own chats, and check the terms of each service.

Page downloads respect robots.txt, use a clear User-Agent, wait between requests and stop at 10 pages per run.

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check .
```

MIT License. Built by [Hamza Malik](https://realhamzamalik.com).
