# omes-iomp-ai-langgraph

巡检对话和知识库服务，用 Python 和 LangGraph 编排。浏览器经 SAS 访问 `/inspection/ai/**`，网关默认转到 `http://127.0.0.1:10012`（`OMES_AI_URL`）。管理端菜单是「AI助手」和「AI知识库」。本模块不进 Maven。

接口文档在 http://127.0.0.1:10012/docs 。分组为对话编排和知识库，外层是 `code`、`msg`、`data`。

## 编排

`route` 让模型只输出一个执行器 id，再进入对应节点。每个节点是 LangGraph 的 ReAct 代理。

| 执行器 | 范围 |
| --- | --- |
| `device-agent` | 设备台账、产品型号、设备组、采集和运行在线记录 |
| `alarm-agent` | 设备告警记录、告警等级和条数 |
| `inspection-agent` | 巡检任务、计划、记录、模板、项目和人员 |
| `scene-agent` | 场景树、组态画面和网关连接 |
| `health-agent` | 设备健康得分、健康等级和评分模板 |
| `dispatch-agent` | 主生产计划、生产订单和生产流程 |
| `production-agent` | 产线、工艺、原料、BOM 和工序仿真 |
| `ops-agent` | 站内消息、通知、同步事务、定时任务和文件目录 |
| `knowledge-agent` | 检索知识库；只有用户明确要求保存时才写入 |

门户工具来自本目录 `portal-apis.tsv`，可用 `PORTAL_APIS_TSV` 换成别的文件。另外挂着汇总、巡检记录和知识库工具。汇总工具在 OpenAI 兼容接口里把名字中的点换成下划线（`device_data_summary`），说明文字不变。

多轮带入模型的历史是最近 6 条，每条 1500 字。消息接近 4000 token 时，更早的一段由 `SummarizationMiddleware` 压成摘要，最近 4 条保持原文。请求带 `num_ctx: 16384`。思考内容不回灌到下一轮。流式事件名是 `session`、`status`、`thought`、`answer`、`final`、`done`，失败时是 `error`。路由过程不推给浏览器。

管理端聊天窗走 CopilotKit。浏览器访问 `/inspection/ai/copilotkit`，仍由网关转到本服务。`default` 沿用上面的路由；其余执行器 id 固定进入对应节点。会话 id 与原来的 `sessionId` 是同一条记录。

## 状态与配置

会话标题和操作人写在本目录 `data/sessions.db`。对话内容用 LangGraph 的 `PostgresSaver`，一个会话一条线程。连接读仓库 `config/ai.properties` 里的 `db_host`、`db_schema`、`db_username`、`db_password`，和其它模块同一个库。

知识库向量默认在 Qdrant 集合 `omes_inspection_kb_langgraph`，读写用 LangChain 的 `QdrantVectorStore`。文档列表只留在当前进程，重启后列表为空，向量还在。更早直接写入的向量是扁平 payload，需要重新入库才能被检索到。

| 变量 | 用途 | 未设置时 |
| --- | --- | --- |
| `SPRING_AI_OPENAI_API_KEY` 或 `DMR_API_KEY` | 模型密钥 | `docker` |
| `SPRING_AI_OPENAI_BASE_URL` 或 `DMR_BASE_URL` | OpenAI 兼容地址 | `http://localhost:11434/v1` |
| `SPRING_AI_OPENAI_CHAT_MODEL` 或 `DMR_CHAT_MODEL` | 对话模型 | `qwen3.5:4b` |
| `SPRING_AI_OPENAI_EMBEDDING_MODEL` 或 `DMR_EMBED_MODEL` | 向量模型 | `granite-embedding:278m` |
| `AI_PORTAL_BASE_URL` | 门户（Admin） | `http://127.0.0.1:10010` |
| `PORTAL_APIS_TSV` | 门户接口目录 | 本目录 `portal-apis.tsv` |
| `OMES_INTERNAL_SERVICE_KEY` | 与 SAS、Admin 一致的内部密钥 | 与网关默认值相同 |
| `QDRANT_HOST`、`QDRANT_PORT`、`QDRANT_COLLECTION` | 向量库 | `localhost:6333`，集合见上 |

## Docker

镜像是 [docker/ai/Dockerfile](../docker/ai/Dockerfile)。`.\docker\docker.ps1 up` 会带上本服务、Qdrant，以及 Compose 里的对话模型和向量模型。容器内数据库主机是 `postgres:5432`，门户是 `http://admin:10010`，向量库是 `qdrant:6333`。账号口令仍读仓库 `config/ai.properties`。SAS 在 Compose 里把 `OMES_AI_URL` 设为 `http://ai:10012`。单独构建和模型名称见 [docker 部署模块](../docker/README.md)。

## 启动

需要 Python 3.10 或更高。在本目录执行：

```powershell
if (-not (Test-Path .\.venv\Scripts\python.exe)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --host 0.0.0.0 --port 10012
```

`create_app` 是工厂函数，最后一条必须带 `--factory`。看到 `Uvicorn running on http://0.0.0.0:10012` 后打开上面的 `/docs`。按 `Ctrl+C` 停止。

测试在本目录执行：

```powershell
.\.venv\Scripts\python.exe -m pytest
```
