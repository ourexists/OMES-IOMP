from langchain_core.messages import AIMessage

from app.agents.compress import drop_replayed_reasoning


def test_thinking_is_not_sent_again():
    message = AIMessage(
        content="<think>先算一下</think>在线 6 台",
        additional_kwargs={"reasoning_content": "先算一下"},
    )
    cleaned = drop_replayed_reasoning([message])[0]
    assert cleaned.content == "在线 6 台"
    assert "reasoning_content" not in cleaned.additional_kwargs

