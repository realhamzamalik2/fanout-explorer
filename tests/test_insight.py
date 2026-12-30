import pytest

from fanout_explorer.insight import explain, language
from fanout_explorer.lang import terms
from fanout_explorer.model import Chat, Message, SubQuery


def look(asked, searched):
    chat = Chat("chatgpt", messages=[Message(1, asked, [SubQuery(searched)])])
    explain(chat)
    return chat.messages[0].searches[0]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("best hiking trails", "en"),
        ("북한산 초보 코스 2026", "ko"),
        ("Samsung 냉장고 추천", "ko"),
        ("舞茸 サプリ 一覧", "ja"),
        ("灰树花 市场规模", "zh"),
        ("Bukhansan (北漢山) is a mountain in Seoul", "en"),
    ],
)
def test_language(text, expected):
    assert language(text) == expected


def test_added_words_and_year():
    query = look("best robot vacuum for pet hair", "best robot vacuums pet hair 2026 tested")
    assert query.added == ["2026", "tested"]
    assert query.tags == ["year", "reviews"]


def test_language_switch():
    assert "Korean" in look("best hiking trails near Seoul", "서울 근교 등산 코스 추천").tags


def test_korean_particles_do_not_count_as_added():
    query = look("북한산은 겨울에 초보자에게 안전한가요?", "북한산 겨울 초보자 안전 아이젠")
    assert query.added == ["아이젠"]


def test_words_from_earlier_messages_are_not_added():
    first = Message(1, "robot vacuum", [])
    second = Message(2, "which is cheapest?", [SubQuery("cheapest robot vacuum Korea")])
    explain(Chat("claude", messages=[first, second]))
    assert second.searches[0].added == ["Korea"]


def test_word_forms_match():
    assert terms("hiking hikes hike") == ["hik", "hik", "hik"]
    assert terms("running runs") == ["run", "run"]
    assert terms("청소기는 청소기를") == ["청소기", "청소기"]
