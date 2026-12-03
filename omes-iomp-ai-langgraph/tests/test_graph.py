from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.config import Settings
from app.errors import BusinessError
from app.agents import Orchestrator, make_react, parse_agent_id
from app.knowledge import KnowledgeBase
from app.portal import PortalClient


class ScriptModel:
    def __init__(self, text):
        self.text = text

    def invoke(self, messages, **kwargs):
        return AIMessage(content=self.text)


class FixedAgent:
    def invoke(self, state):
        return {"messages": list(state["messages"]) + [AIMessage(content="在线 3 台")]}

    def stream(self, state, stream_mode=None):
        yield AIMessage(content="<think>先数</think>在线 3 台")


class ReplyModel(BaseChatModel):
    replies: list[str]

    @property
    def _llm_type(self) -> str:
        return "reply"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        text = self.replies.pop(0) if self.replies else ""
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])


def test_tool_errors_stay_in_the_tool_message():
    def boom() -> str:
        """Raise on purpose."""
        raise RuntimeError("portal down")

    class ToolModel(BaseChatModel):
        @property
        def _llm_type(self) -> str:
            return "tool"

        def bind_tools(self, tools, *, tool_choice=None, **kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            if any(getattr(message, "type", "") == "tool" for message in messages):
                return ChatResult(generations=[ChatGeneration(message=AIMessage(content="查失败了"))])
            return ChatResult(generations=[ChatGeneration(message=AIMessage(
                content="",
                tool_calls=[{"name": "boom", "args": {}, "id": "1"}],
            ))])

    agent = make_react(ToolModel(), [boom], "用业务语言回答")
    result = agent.invoke({"messages": [HumanMessage(content="查一下")]})
    tools = [message for message in result["messages"] if getattr(message, "type", "") == "tool"]
    assert tools[0].content == "调用失败: portal down"


def test_react_agent_returns_the_model_text():
    agent = make_react(ReplyModel(replies=["在线 3 台"]), [], "用业务语言回答")
    result = agent.invoke({"messages": [HumanMessage(content="几台在线")]})
    assert result["messages"][-1].content == "在线 3 台"
    assert any("SummarizationMiddleware" in name for name in agent.get_graph().nodes)


def test_parse_uses_the_line_that_names_one_agent():
    assert parse_agent_id("device-agent") == "device-agent"
    text = "device-agent\nalarm-agent\n用这个\nknowledge-agent"
    assert parse_agent_id(text) == "knowledge-agent"
    try:
        parse_agent_id("device-agent alarm-agent")
        raise AssertionError("two ids on one line should not pick")
    except BusinessError:
        pass


def test_router_streams_thinking_before_the_id_is_chosen(tmp_path):
    class StreamingModel:
        def stream(self, messages, **kwargs):
            yield AIMessage(content="<think>先看设备</think>")
            yield AIMessage(content="device-agent")

        def invoke(self, messages, **kwargs):
            return AIMessage(content="<think>先看设备</think>device-agent")

    settings = Settings(
        vector_provider="memory",
        base_url="http://127.0.0.1:9/v1",
        internal_key="",
        session_db=tmp_path / "sessions.db",
    )
    orchestrator = Orchestrator(
        StreamingModel(),
        PortalClient("http://127.0.0.1:9"),
        KnowledgeBase(settings),
        settings.portal_tsv,
        react_factory=lambda model, tools, prompt: FixedAgent(),
    )
    events = list(orchestrator.events([HumanMessage(content="现在有几台设备在线")]))
    thoughts = [payload for kind, payload in events if kind == "thought"]
    answers = [index for index, (kind, _) in enumerate(events) if kind == "answer"]
    assert thoughts[0] == "先看设备"
    assert events.index(("thought", "先看设备")) < answers[0]
    assert events[-1][1].selected_agent_id == "device-agent"
    assert "先看设备" in events[-1][1].thought
    assert "先数" in events[-1][1].thought


def test_context_summary_streams_as_thinking(tmp_path):
    class SummaryThenAnswer:
        def invoke(self, state):
            return {"messages": list(state["messages"]) + [AIMessage(content="已为您生成柱状图")]}

        def stream(self, state, stream_mode=None):
            yield HumanMessage(
                content="Here is a summary of the conversation to date:\n\n## SESSION INTENT\n\nChart.",
                additional_kwargs={"lc_source": "summarization"},
            )
            yield AIMessage(content="已为您生成柱状图")

    settings = Settings(
        vector_provider="memory",
        base_url="http://127.0.0.1:9/v1",
        internal_key="",
        session_db=tmp_path / "sessions.db",
    )
    orchestrator = Orchestrator(
        ScriptModel("device-agent"),
        PortalClient("http://127.0.0.1:9"),
        KnowledgeBase(settings),
        settings.portal_tsv,
        react_factory=lambda model, tools, prompt: SummaryThenAnswer(),
    )
    events = list(orchestrator.events([HumanMessage(content="做成柱状图")]))
    assert ("answer", "已为您生成柱状图") in events
    assert any(kind == "thought" and "SESSION INTENT" in payload for kind, payload in events)
    assert "summary of the conversation" not in events[-1][1].final_answer
    assert "SESSION INTENT" in events[-1][1].thought


def test_router_graph_runs_the_selected_agent(tmp_path):
    settings = Settings(
        vector_provider="memory",
        base_url="http://127.0.0.1:9/v1",
        internal_key="",
        session_db=tmp_path / "sessions.db",
    )
    orchestrator = Orchestrator(
        ScriptModel("先看设备\ndevice-agent"),
        PortalClient("http://127.0.0.1:9"),
        KnowledgeBase(settings),
        settings.portal_tsv,
        react_factory=lambda model, tools, prompt: FixedAgent(),
    )
    outcome = orchestrator.run([HumanMessage(content="现在有几台设备在线")])
    assert outcome.selected_agent_id == "device-agent"
    assert outcome.final_answer == "在线 3 台"

    events = list(orchestrator.events([HumanMessage(content="现在有几台设备在线")]))
    assert ("thought", "先数") in events
    assert ("answer", "在线 3 台") in events
    assert events[-1][0] == "outcome"
    assert events[-1][1].selected_agent_id == "device-agent"
