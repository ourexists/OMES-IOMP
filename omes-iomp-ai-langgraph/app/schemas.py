from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")

AGENT = "AI巡检报告-Agent工具编排"
KNOWLEDGE = "AI巡检报告-知识库子模块"


class ApiResponse(BaseModel, Generic[T]):
    code: int = 200
    msg: str = "操作成功"
    data: T | None = None


class ChatRequest(BaseModel):
    message: str | None = Field(None, description="用户问题")
    sessionId: str | None = Field(None, description="已有会话。空则新建")
    history: list[str] | None = Field(None, description="前端历史。服务按会话记录组装上下文")
    selectedAgents: list[str] | None = Field(None, description="前端指定的执行器。路由仍由服务选择")


class NodeReply(BaseModel):
    agentName: str | None = None
    role: str | None = None
    content: str | None = None


class ChatResult(BaseModel):
    finalAnswer: str = ""
    nodeReplies: list[NodeReply] = Field(default_factory=list)
    usedAgents: list[str] = Field(default_factory=list)
    sessionId: str | None = None


class ChatConfig(BaseModel):
    maxHistory: int
    memoryWindowMessages: int
    shortTermTtlMinutes: int
    maxMessageLength: int
    enabledAgents: list[str]


class SessionCreate(BaseModel):
    title: str | None = None


class SessionCreated(BaseModel):
    sessionId: str


class SessionView(BaseModel):
    sessionId: str
    title: str | None = None
    operatorId: str | None = None
    createdAt: str | None = None
    updatedAt: str | None = None


class MessageView(BaseModel):
    id: str
    sessionId: str
    role: str
    content: str
    createdAt: str | None = None


class Deleted(BaseModel):
    deleted: bool
    sessionId: str | None = None


class KnowledgeDocument(BaseModel):
    id: str
    title: str
    category: str
    source: str
    chunkCount: int
    createdAt: int
    preview: str | None = None


class DocumentList(BaseModel):
    documents: list[KnowledgeDocument]
    provider: str | None = None


class KnowledgeDeleted(BaseModel):
    deleted: bool = True


class AskRequest(BaseModel):
    question: str | None = None
    topK: int | None = Field(None, description="命中条数，默认取配置")


class KnowledgeHit(BaseModel):
    docId: str | None = None
    title: str | None = None
    text: str = ""
    score: float = 0


class AskResult(BaseModel):
    answer: str = ""
    references: list[KnowledgeHit] = Field(default_factory=list)


class ExtractResult(BaseModel):
    text: str
    title: str | None = None


class IngestRequest(BaseModel):
    knowledgeType: str | None = Field(None, description="structured 或 unstructured")
    sourceName: str | None = None
    category: str | None = Field(None, description="fault、standard、guide、asset、inspection")
    textContent: str | None = None
    structuredContent: str | None = Field(None, description="JSON 对象或数组的字符串")


class IngestResult(BaseModel):
    ingested: int
    provider: str | None = None


class ReindexRequest(BaseModel):
    limit: int | None = Field(None, description="同步的巡检记录条数，默认 50")


class ReindexResult(BaseModel):
    indexed: int
    provider: str | None = None
