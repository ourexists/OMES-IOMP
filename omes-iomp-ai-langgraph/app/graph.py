import json
from dataclasses import dataclass

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import StructuredTool
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field
from typing import TypedDict

from app.errors import BusinessError
from app.knowledge import KnowledgeBase
from app.portal import PortalClient, catalog_tools, load_catalog, summary_tools
from app.speech import LiveSpeech, hide_thinker_names, message_parts, spoken_from_messages, thought_beside

REPLY = "用业务语言直接回答。\n不要写出内部角色或组件名称，也不要交代是谁查到的。"
PORTAL = (
    "每个管理接口是独立工具。路径变量放 path，查询参数放 query，请求体放 body，没有就省略。\n"
    "分页请求体带 page 和 pageSize。\n"
    "删除、修改、启停、下发和派工，只有用户明确要求这一操作时才调用。\n"
    "只根据工具返回回答，没有的数字和状态不要编。"
)


@dataclass(frozen=True)
class AgentSpec:
    agent_id: str
    description: str
    rules: str


SPECS = (
    AgentSpec(
        "device-agent",
        "设备台账、产品型号、设备组、采集和运行在线记录，以及在线、离线、运行、停止数量",
        "设备、产品、设备组和运行在线记录走对应接口，数量也可以用汇总工具。\n" + PORTAL,
    ),
    AgentSpec(
        "alarm-agent",
        "设备告警记录、告警等级和条数",
        "告警记录和告警等级走对应接口，条数也可以用汇总工具。不要编造根因。\n" + PORTAL,
    ),
    AgentSpec(
        "inspection-agent",
        "巡检任务、计划、记录、模板、项目和人员",
        "巡检任务、计划、记录、模板、项目和人员走对应接口，概况也可以用汇总工具。\n" + PORTAL,
    ),
    AgentSpec(
        "scene-agent",
        "场景树、组态画面和网关连接",
        "场景、组态和网关走对应接口。不要编造经纬度或协议参数。\n" + PORTAL,
    ),
    AgentSpec(
        "health-agent",
        "设备健康得分、健康等级和评分模板",
        "健康得分、等级和评分模板走对应接口。没有设备编号时不要猜分数。\n" + PORTAL,
    ),
    AgentSpec(
        "dispatch-agent",
        "主生产计划、生产订单和生产流程",
        "主生产计划、生产订单和生产流程走对应接口。不要编造排程结果。\n" + PORTAL,
    ),
    AgentSpec(
        "production-agent",
        "产线、工艺、原料、BOM 和工序仿真",
        "产线、工艺、原料、BOM 和工序仿真走对应接口。不要编造配比。\n" + PORTAL,
    ),
    AgentSpec(
        "ops-agent",
        "站内消息、通知、同步事务、定时任务和文件目录",
        "消息、通知、同步事务、定时任务和文件目录走对应接口。不要编造失败原因。\n" + PORTAL,
    ),
    AgentSpec(
        "knowledge-agent",
        "检索点检知识库；仅当用户明确要求保存时写入知识库",
        "回答知识问题时先检索知识库，只引用查到的内容。\n只有用户明确要求保存、入库时才写入。\n不要把检索结果写成 JSON。",
    ),
)
AGENT_IDS = [spec.agent_id for spec in SPECS]


class Outcome:
    def __init__(self, selected_agent_id: str, thought: str, final_answer: str):
        self.selected_agent_id = selected_agent_id
        self.thought = thought
        self.final_answer = final_answer


class GraphState(TypedDict, total=False):
    messages: list
    selected: str
    answer: str
    thought: str


class _SearchArgs(BaseModel):
    question: str | None = Field(None, description="用户问题")
    topK: int | None = Field(None, description="返回条数，默认 5")


class _IngestArgs(BaseModel):
    knowledgeType: str | None = Field(None, description="知识类型，structured 或 unstructured")
    sourceName: str | None = Field(None, description="知识来源名称，可选")
    textContent: str | None = Field(None, description="非结构化文本内容")
    structuredContent: str | None = Field(None, description="结构化 JSON 内容")


def parse_agent_id(text: str | None, ids: list[str] | None = None) -> str:
    known = ids or AGENT_IDS
    if text is None or not text.strip():
        raise BusinessError("没有返回结果")
    for line in reversed([line.strip() for line in text.splitlines() if line.strip()]):
        hits = [agent_id for agent_id in known if agent_id in line]
        if len(hits) == 1:
            return hits[0]
    raise BusinessError("没有返回结果")


def choose_agent(model, messages, specs=SPECS) -> str:
    selected = None
    for kind, payload in iter_choice(model, messages, specs):
        if kind == "selected":
            selected = payload
    if not selected:
        raise BusinessError("没有返回结果")
    return selected


def iter_choice(model, messages, specs=SPECS):
    """Stream the router. Thinking is yielded as it arrives; the id is the last event."""
    catalog = "\n".join(f"- {spec.agent_id}: {spec.description}" for spec in specs)
    system = "按用户问题选择一个执行器。只输出执行器 id，不要解释。\n" + catalog
    speech = LiveSpeech()
    shown = ""
    for chunk in _model_chunks(model, [SystemMessage(content=system), *messages]):
        text, reasoning = message_parts(chunk)
        speech.push_reasoning(reasoning)
        speech.push_text(text)
        thought = hide_thinker_names(speech.thought)
        if thought and thought != shown:
            shown = thought
            yield ("thought", thought)
    ids = [spec.agent_id for spec in specs]
    raw = speech.text_raw
    try:
        selected = parse_agent_id(speech.answer.strip() or raw, ids)
    except BusinessError:
        try:
            selected = parse_agent_id(raw, ids)
        except BusinessError as ex:
            raise BusinessError("执行失败: " + hide_thinker_names(str(ex))) from ex
    yield ("selected", selected)


def _model_chunks(model, messages):
    stream = getattr(model, "stream", None)
    if not callable(stream):
        yield model.invoke(messages)
        return
    yield from stream(messages)


def _tool_failure(exc, _request) -> str:
    message = str(exc).strip() or exc.__class__.__name__
    return "调用失败: " + message


def make_react(model, tools, prompt: str):
    from langchain.agents import create_agent
    from langchain.agents.middleware import SummarizationMiddleware, ToolErrorMiddleware

    from app.compress import ReasoningMiddleware

    # Framework counts tokens. 4000 tokens starts a summary; the latest 4 messages stay verbatim.
    return create_agent(
        model,
        tools,
        system_prompt=prompt,
        middleware=[
            SummarizationMiddleware(model, trigger=("tokens", 4000), keep=("messages", 4)),
            ReasoningMiddleware(),
            ToolErrorMiddleware(_tool_failure),
        ],
    )


class Orchestrator:
    def __init__(self, model, portal: PortalClient, knowledge: KnowledgeBase, tsv_path, react_factory=None):
        self.model = model
        self.knowledge = knowledge
        factory = react_factory or make_react
        endpoints = load_catalog(tsv_path)
        tools = catalog_tools(portal, endpoints)
        for agent_id, extra in summary_tools(portal).items():
            tools.setdefault(agent_id, []).extend(extra)
        tools["knowledge-agent"] = _knowledge_tools(knowledge)
        self.agents = {}
        for spec in SPECS:
            instruction = spec.rules.strip() + "\n" + REPLY
            self.agents[spec.agent_id] = factory(model, tools.get(spec.agent_id, []), instruction)
        self.graph = _compile(self)

    def agent_ids(self) -> list[str]:
        return list(AGENT_IDS)

    def run(self, messages) -> Outcome:
        try:
            state = self.graph.invoke({"messages": list(messages), "selected": ""})
        except BusinessError:
            raise
        except Exception as ex:
            raise BusinessError("执行失败: " + hide_thinker_names(str(ex))) from ex
        return Outcome(state.get("selected") or "", state.get("thought") or "", state.get("answer") or "")

    def events(self, messages, selected: str | None = None):
        router_thought = ""
        if not selected:
            for kind, payload in iter_choice(self.model, messages):
                if kind == "selected":
                    selected = payload
                elif kind == "thought":
                    router_thought = payload
                    yield ("thought", payload)
        elif selected not in self.agents:
            raise BusinessError("没有返回结果")
        agent = self.agents[selected]
        speech = LiveSpeech()
        shown = [router_thought, ""]
        tool_sent = False
        try:
            stream = agent.stream({"messages": list(messages)}, stream_mode="messages")
        except TypeError:
            stream = _single_shot(agent, messages)
        try:
            for item in stream:
                message = item[0] if isinstance(item, tuple) else item
                if _tool_only(message):
                    if not tool_sent:
                        tool_sent = True
                        yield ("status", "tool")
                    continue
                text, reasoning = message_parts(message)
                speech.push_reasoning(reasoning)
                speech.push_text(text)
                thought = _with_router(
                    router_thought,
                    thought_beside(hide_thinker_names(speech.thought), hide_thinker_names(speech.answer)),
                )
                answer = hide_thinker_names(speech.answer)
                if thought != shown[0]:
                    shown[0] = thought
                    tool_sent = False
                    yield ("thought", thought)
                if answer != shown[1]:
                    shown[1] = answer
                    tool_sent = False
                    yield ("answer", answer)
        except BusinessError:
            raise
        except Exception as ex:
            raise BusinessError("执行失败: " + hide_thinker_names(str(ex))) from ex
        answer = hide_thinker_names(speech.answer)
        thought = _with_router(router_thought, thought_beside(hide_thinker_names(speech.thought), answer))
        yield ("outcome", Outcome(selected, thought, answer))


def _compile(orchestrator: "Orchestrator"):
    def route(state: GraphState):
        return {"selected": choose_agent(orchestrator.model, state.get("messages") or [])}

    def make_act(agent_id: str):
        def act(state: GraphState):
            incoming = list(state.get("messages") or [])
            result = orchestrator.agents[agent_id].invoke({"messages": incoming})
            produced = result.get("messages") or []
            fresh = produced[len(incoming):] if len(produced) >= len(incoming) else produced
            answer, thought = spoken_from_messages(fresh or produced)
            answer = hide_thinker_names(answer)
            thought = thought_beside(hide_thinker_names(thought), answer)
            return {"messages": fresh, "selected": agent_id, "answer": answer, "thought": thought}

        return act

    graph = StateGraph(GraphState)
    graph.add_node("route", route)
    for agent_id in orchestrator.agents:
        graph.add_node(agent_id, make_act(agent_id))
    graph.add_edge(START, "route")
    graph.add_conditional_edges(
        "route",
        lambda state: state.get("selected") or "",
        {agent_id: agent_id for agent_id in orchestrator.agents},
    )
    for agent_id in orchestrator.agents:
        graph.add_edge(agent_id, END)
    return graph.compile()


def _with_router(router_thought: str, thought: str) -> str:
    if not router_thought:
        return thought
    if not thought or thought.startswith(router_thought):
        return router_thought if not thought else thought
    return router_thought + "\n\n" + thought


def _single_shot(agent, messages):
    result = agent.invoke({"messages": list(messages)})
    produced = result.get("messages") or []
    fresh = produced[len(messages):] if len(produced) >= len(messages) else produced
    for message in fresh or produced:
        yield message


def _tool_only(message) -> bool:
    if message is None:
        return False
    if getattr(message, "type", "") == "tool":
        return True
    calls = getattr(message, "tool_calls", None) or getattr(message, "tool_call_chunks", None)
    if not calls:
        return False
    text, reasoning = message_parts(message)
    return not text.strip() and not reasoning.strip()


def _knowledge_tools(knowledge: KnowledgeBase) -> list:
    def search(question: str | None = None, topK: int | None = None) -> str:
        matches = knowledge.search_texts(question or "", 5 if topK is None or topK <= 0 else topK)
        return json.dumps({
            "toolName": "knowledge.search",
            "success": True,
            "message": "知识库检索完成",
            "data": {"question": question, "topK": topK, "matches": matches, "source": "local"},
        }, ensure_ascii=False)

    def ingest(knowledgeType: str | None = None, sourceName: str | None = None,
               textContent: str | None = None, structuredContent: str | None = None) -> str:
        count = knowledge.ingest({
            "knowledgeType": knowledgeType,
            "sourceName": sourceName,
            "textContent": textContent,
            "structuredContent": structuredContent,
        })
        return json.dumps({
            "toolName": "knowledge.ingest",
            "success": True,
            "message": "知识入库完成",
            "data": {"ingested": count, "provider": knowledge.provider_summary(), "source": "local"},
        }, ensure_ascii=False)

    return [
        StructuredTool.from_function(search, name="knowledge_search", description="检索知识库并返回最相关内容", args_schema=_SearchArgs),
        StructuredTool.from_function(ingest, name="knowledge_ingest", description="向知识库写入结构化或非结构化内容", args_schema=_IngestArgs),
    ]


def to_history(rows: list[dict]) -> list:
    messages = []
    for row in rows:
        content = (row.get("content") or "").strip()
        role = (row.get("role") or "").strip().lower()
        if not content:
            continue
        if role == "user":
            messages.append(HumanMessage(content=content))
        elif role == "assistant-final":
            messages.append(AIMessage(content=content))
    return messages
