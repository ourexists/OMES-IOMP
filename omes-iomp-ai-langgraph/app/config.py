from pathlib import Path
from urllib.parse import quote, urlparse

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TSV = ROOT / "portal-apis.tsv"
SHARED_DB = ROOT.parent / "config" / "config.properties"


def ollama_host(base_url: str) -> str | None:
    """Ollama 原生地址。OpenAI 兼容的 /v1 后缀去掉，其它地址返回 None。"""
    parsed = urlparse(base_url or "")
    if parsed.port != 11434 or not parsed.scheme or not parsed.hostname:
        return None
    return f"{parsed.scheme}://{parsed.hostname}:{parsed.port}"


def _shared_db(name: str, fallback: str) -> str:
    if not SHARED_DB.is_file():
        return fallback
    for line in SHARED_DB.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        if key.strip() == name:
            return value.strip()
    return fallback


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", populate_by_name=True)

    port: int = Field(10012, validation_alias=AliasChoices("AI_PORT"))
    api_key: str = Field(
        "docker",
        validation_alias=AliasChoices("SPRING_AI_OPENAI_API_KEY", "DMR_API_KEY"),
    )
    base_url: str = Field(
        "http://localhost:11434/v1",
        validation_alias=AliasChoices("SPRING_AI_OPENAI_BASE_URL", "DMR_BASE_URL"),
    )
    chat_model: str = Field(
        "qwen3.5:4b",
        validation_alias=AliasChoices("SPRING_AI_OPENAI_CHAT_MODEL", "DMR_CHAT_MODEL"),
    )
    embed_model: str = Field(
        "granite-embedding:278m",
        validation_alias=AliasChoices("SPRING_AI_OPENAI_EMBEDDING_MODEL", "DMR_EMBED_MODEL"),
    )
    portal_base_url: str = Field(
        "http://127.0.0.1:10010",
        validation_alias=AliasChoices("AI_PORTAL_BASE_URL"),
    )
    portal_tsv: Path = Field(DEFAULT_TSV, validation_alias=AliasChoices("PORTAL_APIS_TSV"))
    internal_key: str = Field(
        "d41ab5d5775f90e753d2cba0b3099e6523c285864e64a2ac6c46cbdcdb216091",
        validation_alias=AliasChoices("OMES_INTERNAL_SERVICE_KEY"),
    )
    vector_provider: str = Field("qdrant", validation_alias=AliasChoices("AGENT_VECTOR_PROVIDER"))
    qdrant_host: str = Field("localhost", validation_alias=AliasChoices("QDRANT_HOST"))
    qdrant_port: int = Field(6333, validation_alias=AliasChoices("QDRANT_PORT"))
    qdrant_collection: str = Field(
        "omes_inspection_kb_langgraph",
        validation_alias=AliasChoices("QDRANT_COLLECTION"),
    )
    qdrant_api_key: str = Field("", validation_alias=AliasChoices("QDRANT_API_KEY"))
    qdrant_use_tls: bool = Field(False, validation_alias=AliasChoices("QDRANT_USE_TLS"))
    top_k: int = Field(5, validation_alias=AliasChoices("AI_TOP_K"))
    max_history: int = Field(20, validation_alias=AliasChoices("AI_MAX_HISTORY"))
    memory_window: int = Field(6, validation_alias=AliasChoices("AI_MEMORY_WINDOW"))
    max_message_length: int = Field(2000, validation_alias=AliasChoices("AI_MAX_MESSAGE_LENGTH"))
    session_db: Path = Field(ROOT / "data" / "sessions.db", validation_alias=AliasChoices("AI_SESSION_DB"))
    db_host: str = Field(_shared_db("db_host", "127.0.0.1:5432"), validation_alias=AliasChoices("db_host", "DB_HOST"))
    db_schema: str = Field(_shared_db("db_schema", "omes"), validation_alias=AliasChoices("db_schema", "DB_SCHEMA"))
    db_username: str = Field(_shared_db("db_username", "postgres"), validation_alias=AliasChoices("db_username", "DB_USERNAME"))
    db_password: str = Field(_shared_db("db_password", "postgres"), validation_alias=AliasChoices("db_password", "DB_PASSWORD"))

    @property
    def memory_window_messages(self) -> int:
        if self.memory_window > 0:
            return self.memory_window
        return max(1, self.max_history)

    @property
    def postgres_uri(self) -> str:
        user = quote(self.db_username, safe="")
        password = quote(self.db_password, safe="")
        return f"postgresql://{user}:{password}@{self.db_host}/{self.db_schema}?sslmode=disable"

    @property
    def qdrant_url(self) -> str:
        scheme = "https" if self.qdrant_use_tls else "http"
        return f"{scheme}://{self.qdrant_host}:{self.qdrant_port}"
