"""Read-only SQL. SQLGlot checks the statement before SQLAlchemy runs it."""

from sqlalchemy import create_engine, inspect, text
from sqlglot import exp
import sqlglot

from app.errors import BusinessError

_MAX_ROWS = 500
_MAX_TABLES = 40
_BANNED = {
    "t_equip_collect",
    "t_workshop_collect",
    "t_equip_realtime",
    "checkpoint",
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
    "checkpoint_migrations",
    "session",
    "analysis_context",
    "dataset",
    "file_object",
    "knowledge_doc",
    "knowledge_chunk",
    "knowledge_audit",
    "operator_fact",
    "ai",
}
_SECRET = ("password", "secret", "oauth", "credential", "token")
_engine = None


def app_engine(url: str):
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
        return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 5})
    if url.startswith("sqlite"):
        return create_engine(url, pool_pre_ping=True, connect_args={"check_same_thread": False})
    return create_engine(url, pool_pre_ping=True)


def default_engine():
    global _engine
    if _engine is None:
        from app.config import Settings

        _engine = app_engine(Settings().postgres_uri)
    return _engine


def validate_select(sql: str, dialect: str = "postgres") -> str:
    if not sql or not sql.strip():
        raise BusinessError("SQL 为空")
    try:
        trees = [tree for tree in sqlglot.parse(sql, read=dialect) if tree is not None]
    except sqlglot.errors.ParseError as ex:
        raise BusinessError("SQL 无法解析") from ex
    if len(trees) != 1 or not isinstance(trees[0], (exp.Select, exp.Union)):
        raise BusinessError("只允许一条查询")
    tree = trees[0]
    for table in tree.find_all(exp.Table):
        if _banned(table.name) or _banned(table.db):
            raise BusinessError("该表不能查询")
    if isinstance(tree, exp.Select) and tree.args.get("limit") is None:
        tree = tree.limit(_MAX_ROWS)
    return tree.sql(dialect=dialect)


def get_schema(engine=None) -> list[dict]:
    insp = inspect(engine or default_engine())
    found = []
    for name in insp.get_table_names():
        if _banned(name):
            continue
        columns = [column["name"] for column in insp.get_columns(name)[:32]]
        found.append({"table": name, "columns": columns})
        if len(found) >= _MAX_TABLES:
            break
    return found


def query_database(sql: str, engine=None) -> list[dict]:
    engine = engine or default_engine()
    dialect = "postgres" if engine.dialect.name.startswith("postgres") else engine.dialect.name
    checked = validate_select(sql, dialect)
    with engine.begin() as conn:
        if dialect == "postgres":
            conn.execute(text("SET TRANSACTION READ ONLY"))
        result = conn.execute(text(checked))
        columns = list(result.keys())
        return [dict(zip(columns, row)) for row in result.fetchmany(_MAX_ROWS)]


def _banned(name: str | None) -> bool:
    text_name = (name or "").lower()
    if not text_name:
        return False
    if text_name in _BANNED or text_name.startswith("pg_"):
        return True
    return any(word in text_name for word in _SECRET)
