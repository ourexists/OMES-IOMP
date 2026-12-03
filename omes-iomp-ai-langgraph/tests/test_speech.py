from app.agents.speech import LiveSpeech, hide_thinker_names, peel_context_summary, thought_beside


def test_hide_agent_names():
    text = hide_thinker_names("device-agent 与 alarm agent 查到了。智能体（）")
    assert "agent" not in text.lower()
    assert "查到了" in text
    assert "（）" not in text


def test_context_summary_peels_off_the_answer():
    note, answer = peel_context_summary(
        "Here is a summary of the conversation to date:\n\n## SESSION INTENT\n\nChart.\n已为您生成柱状图"
    )
    assert "SESSION INTENT" in note
    assert "Here is a summary" not in note
    assert answer == "已为您生成柱状图"
    assert peel_context_summary("在线 3 台") == ("", "在线 3 台")


def test_think_stream_and_snapshot():
    speech = LiveSpeech()
    speech.push_text("<thi")
    speech.push_text("nk>先看数量</think>在线")
    speech.push_text(" 3 台")
    assert speech.thought == "先看数量"
    assert speech.answer == "在线 3 台"
    speech.push_text("<think>先看数量</think>在线 3 台")
    assert speech.answer == "在线 3 台"
    assert thought_beside(speech.thought, speech.answer) == "先看数量"
    assert thought_beside("在线 3 台", "在线 3 台") == ""
