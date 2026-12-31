import json
from pathlib import Path

import pytest

from fanout_explorer.paste import read_text
from fanout_explorer.readers import ReadError, guess_platform, read_chat

EXAMPLES = Path(__file__).parent.parent / "examples"


def load(name):
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


def texts(message):
    return [query.text for query in message.searches]


def test_chatgpt_message_by_message():
    chat = read_chat(load("chatgpt-seoul-hiking.json"), "chatgpt")
    assert [len(m.searches) for m in chat.messages] == [1, 1, 3, 0]
    assert chat.messages[0].text == "best hiking trails near Seoul for beginners"
    assert chat.messages[2].text.startswith("북한산은")
    assert chat.messages[0].sources and not chat.messages[3].sources


def test_chatgpt_older_tree_follows_the_branch_on_screen():
    def node(role, parent, text="", queries=None):
        meta = {"search_model_queries": {"queries": queries}} if queries else {}
        message = {"author": {"role": role}, "content": {"parts": [text]}, "metadata": meta}
        return {"parent": parent, "message": message}

    data = {
        "title": "t",
        "current_node": "c",
        "mapping": {
            "root": {"parent": None, "message": None},
            "a": node("user", "root", "cats"),
            "old": node("tool", "a", queries=["not on screen"]),
            "b": node("tool", "a", queries=["cat food", "cat food"]),
            "c": node("assistant", "b", "Answer"),
        },
    }
    chat = read_chat(data)
    assert texts(chat.messages[0]) == ["cat food"]


def test_chatgpt_warns_when_older_messages_are_missing():
    data = load("chatgpt-seoul-hiking.json")
    data["page_info"]["has_previous_page"] = True
    assert "Earlier messages are missing" in read_chat(data).warnings[0]


def test_claude_rows():
    chat = read_chat(load("claude-seoul-hiking.json"), "claude")
    assert [len(m.searches) for m in chat.messages] == [2, 1]
    assert not chat.warnings


def test_perplexity_ignores_related_questions():
    data = {
        "entries": [
            {
                "query_str": "a vs b",
                "thread_title": "a vs b",
                "related_queries": ["never searched"],
                "blocks": [
                    {
                        "workflow_block": {
                            "steps": [
                                {"payload": {"queries_payload": {"queries": ["a review", "b"]}}},
                                {"url": "https://x.test/a", "name": "A", "snippet": "s"},
                            ]
                        }
                    }
                ],
            }
        ]
    }
    chat = read_chat(data)
    assert texts(chat.messages[0]) == ["a review", "b"]
    assert chat.messages[0].sources[0].url == "https://x.test/a"


def test_grok_agents_steps_and_x_search():
    def card(agent, step, tool, query):
        return {
            "metadata": {"rolloutId": agent, "stepId": step},
            "toolUsageCard": {"toolUsageCardId": "1", tool: {"args": {"query": query}}},
        }

    data = {
        "conversation": {"title": "Tools"},
        "responses": [
            {"sender": "human", "inputChunks": [{"text": {"text": "compare tools"}}]},
            {
                "sender": "assistant",
                "outputChunks": [
                    card("Agent 1", 0, "webSearch", "tools 2026"),
                    card("Agent 1", 3, "webSearch", "tools price"),
                    card("Agent 2", 0, "xKeywordSearch", "tools opinions"),
                    card("Agent 2", 1, "browsePage", "not a search"),
                ],
            },
        ],
    }
    message = read_chat(data).messages[0]
    assert message.text == "compare tools"
    assert [(q.agent, q.step, q.where) for q in message.searches] == [
        ("Agent 1", 1, "web"),
        ("Agent 1", 2, "web"),
        ("Agent 2", 1, "X"),
    ]


def test_deepseek_rounds():
    data = {
        "data": {
            "biz_data": {
                "title": "T",
                "messages": [
                    {"role": "USER", "fragments": [{"type": "REQUEST", "content": "hi"}]},
                    {
                        "role": "ASSISTANT",
                        "fragments": [
                            {
                                "type": "TOOL_SEARCH",
                                "queries": [{"query": "one"}, {"query": "two"}],
                            },
                            {"type": "THINK", "content": "..."},
                            {"type": "TOOL_SEARCH", "queries": [{"query": "three"}]},
                        ],
                    },
                ],
            }
        }
    }
    chat = read_chat(data)
    assert [(q.text, q.step) for q in chat.messages[0].searches] == [
        ("one", 1),
        ("two", 1),
        ("three", 2),
    ]


@pytest.mark.parametrize("bad", [None, [], {}, {"messages": []}, {"entries": [{"blocks": 3}]}])
def test_unknown_data_gives_a_clear_error(bad):
    with pytest.raises(ReadError):
        read_chat(bad, "chatgpt" if bad == {"messages": []} else "")


def test_guess_platform():
    assert guess_platform(load("chatgpt-seoul-hiking.json")) == "chatgpt"
    assert guess_platform(load("claude-seoul-hiking.json")) == "claude"


def test_paste_lines():
    chat = read_text("Searched the web\n- cat food 2026\n1. cat toys\ncat toys\n", question="cats")
    assert texts(chat.messages[0]) == ["cat food 2026", "cat toys"]
    assert chat.messages[0].searches[0].tags == ["year"]


def test_paste_cut_off_data():
    with pytest.raises(ReadError, match="part of it is missing"):
        read_text('{"messages": [')


def test_claude_page_without_searches_warns_and_keeps_details():
    rows = [{"role": "user", "text": "cats"}, {"role": "assistant", "queries": [], "sources": []}]
    chat = read_chat({"rows": rows, "expected": 2, "details": 'button "Steps"'}, "claude")
    assert "No searches were found" in chat.warnings[0]
    assert chat.details == 'button "Steps"'


def test_sources_without_a_search_are_not_called_memory():
    source = {"url": "https://x.test/a"}
    rows = [{"role": "user", "text": "cats"}, {"role": "assistant", "sources": [source]}]
    message = read_chat({"rows": rows}, "claude").as_dict()["messages"][0]
    assert "no search could be read" in message["silent"]


def test_paste_keeps_numbers_that_belong_to_the_search():
    chat = read_text("2026 best vacuum\n10 best hikes\n2) cat toys", question="x")
    assert texts(chat.messages[0]) == ["2026 best vacuum", "10 best hikes", "cat toys"]


@pytest.mark.parametrize("bad", ['{"chat":{"messages":[{}]}}', '{"chat":{"messages":[]}}'])
def test_incomplete_saved_result(bad):
    with pytest.raises(ReadError, match="not complete"):
        read_text(bad)


def test_korean_year_is_tagged():
    chat = read_text("로봇청소기 추천 2026년", question="로봇청소기")
    assert "year" in chat.messages[0].searches[0].tags


def pages(message):
    return [(page.url, page.status, page.queries) for page in message.sources]


def test_chatgpt_pages_found_and_cited():
    link = "https://a.test/x"
    data = {
        "messages": [
            {"author": {"role": "user"}, "content": {"parts": ["q"]}},
            {
                "author": {"role": "tool"},
                "metadata": {
                    "search_result_groups": [
                        {"entries": [{"url": link, "title": "A"}, {"url": "https://b.test"}]}
                    ]
                },
            },
            {
                "author": {"role": "assistant"},
                "metadata": {
                    "content_references": [
                        {
                            "type": "grouped_webpages",
                            "items": [{"url": f"{link}?utm_source=openai"}],
                        },
                        {"type": "image_group", "images": [{"url": "https://pic.test/1.png"}]},
                    ]
                },
            },
        ]
    }
    message = read_chat(data, "chatgpt").messages[0]
    assert pages(message) == [(link, "cited", []), ("https://b.test", "found", [])]
    assert (message.sources[0].title, message.sources[0].site) == ("A", "a.test")


def test_perplexity_numbers_in_the_answer_are_citations():
    listed = [{"url": f"https://{name}.test", "name": name} for name in "abc"]
    blocks = [
        {"intended_usage": "ask_text", "markdown_block": {"answer": "Yes.[1][3] No.[9]"}},
        {"intended_usage": "web_results", "web_result_block": {"web_results": listed}},
    ]
    chat = read_chat({"entries": [{"query_str": "q", "blocks": blocks}]})
    assert [page.status for page in chat.messages[0].sources] == ["cited", "found", "cited"]


def test_grok_pages_know_their_sub_query():
    def result(url):
        return {"toolResult": {"toolCallId": "7", "webSearch": {"webpages": [{"url": url}]}}}

    chunks = [
        {"toolUsageCard": {"toolUsageCardId": "7", "webSearch": {"args": {"query": "cats"}}}},
        result("https://a.test"),
        result("https://b.test"),
        {
            "toolUsageCard": {
                "toolUsageCardId": "8",
                "browsePage": {"args": {"url": "https://b.test"}},
            }
        },
        {"renderCitation": {"url": "https://a.test"}},
    ]
    responses = [
        {"sender": "human", "message": "q"},
        {"sender": "ASSISTANT", "outputChunks": chunks},
    ]
    chat = read_chat({"responses": responses})
    assert sorted(pages(chat.messages[0])) == [
        ("https://a.test", "cited", ["cats"]),
        ("https://b.test", "opened", ["cats"]),
    ]


def test_deepseek_pages_opened_and_cited():
    fragments = [
        {
            "id": 1,
            "type": "TOOL_SEARCH",
            "queries": [{"query": "one"}, {"query": "two"}],
            "results": [
                {"url": "https://a.test/#1", "query_indexes": [1]},
                {"url": "https://b.test", "query_indexes": [0, 1, 9]},
                {"url": "https://c.test", "query_indexes": []},
            ],
        },
        {"id": 2, "type": "TOOL_OPEN", "result": {"url": "https://a.test/#1"}},
        {"id": 3, "type": "TOOL_OPEN", "result": {"url": "https://b.test"}},
        {"id": 4, "type": "RESPONSE", "references": [{"id": 3, "type": "TOOL_OPEN"}]},
    ]
    messages = [
        {"role": "USER", "fragments": [{"content": "q"}]},
        {"role": "ASSISTANT", "fragments": fragments},
    ]
    chat = read_chat({"data": {"biz_data": {"messages": messages}}})
    assert pages(chat.messages[0]) == [
        ("https://a.test/", "opened", ["two"]),
        ("https://b.test", "cited", ["one", "two"]),
        ("https://c.test", "found", []),
    ]
