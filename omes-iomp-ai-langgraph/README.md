# omes-iomp-ai-langgraph

巡检对话和知识库服务，用 Python 和 LangGraph 编排。浏览器经 SAS 访问 `/inspection/ai/**`，网关默认转到 `http://127.0.0.1:10012`（`OMES_AI_URL`）。管理端菜单是「AI助手」和「AI知识库」。本模块不进 Maven。

接口文档在 http://127.0.0.1:10012/docs 。分组为对话编排和知识库，外层是 `code`、`msg`、`data`。

## 目录

| 目录 | 职责 |
| --- | --- |
| `app/main.py` | HTTP 入口。对话、文件下载、知识库和 CopilotKit |
| `app/chat` | 一轮对话、会话记录和 CopilotKit |
| `app/agents` | 8 个领域代理、路由和主图 |
| `app/analysis` | 告警统计、图表和导出 |
| `app/knowledge` | 知识库入库、检索和文件解析 |
| `app/toolkits` | 查询、分组、图和文件。写文件走 ToolNode |
| `app/chart.py` | ECharts option。领域代理的 `chart_file` 和工具包都用它 |
| `app/portal.py` | 门户目录和 HTTP。领域代理、告警分析用它 |

## 编排

对话先分流。问句是告警统计、图表或导出时，不进领域代理，改走告警分析。同一会话里接着改天数、改图或再导出，仍走这条。其余问题由 `route` 让模型只输出一个执行器 id，再进入对应节点。每个节点是 LangGraph 的 ReAct 代理。主图只有这一条 `route`。

```mermaid
flowchart TD
    subgraph kit [app/toolkits]
        analyzePkg[analyze 分组与异常]
        echarts[chart generate_echarts]
        tools[ToolNode]
        docPkg[document]
        png[chart generate_matplotlib]
        db[database 只读 SQL]
        readerPkg[reader]
        db -.->|挂在节点上，告警回答不调用| tools
        readerPkg -.->|挂在节点上，告警回答不调用| tools
    end
    msg[用户消息] --> chat[app/chat ChatService]
    chat --> who{固定执行器 id}
    who -->|default 或普通对话| alarm{is_alarm_analysis}
    alarm -->|是| lane[app/analysis]
    lane --> page[告警分页]
    page --> analyzePkg
    analyzePkg --> echarts
    echarts --> file{要文件}
    file -->|否| blocks[写出 blocks]
    file -->|Excel PDF Word PPT PNG| invoke[invoke_tools]
    invoke --> tools
    tools --> docPkg
    tools --> png
    docPkg --> blocks
    png --> blocks
    blocks --> stop[结束]
    subgraph main [主图]
        startNode[START] --> route[route]
        route --> device[device-agent]
        route --> alarmAgent[alarm-agent]
        route --> inspection[inspection-agent]
        route --> scene[scene-agent]
        route --> health[health-agent]
        route --> dispatch[dispatch-agent]
        route --> production[production-agent]
        route --> knowledge[knowledge-agent]
        device --> endNode[END]
        alarmAgent --> endNode
        inspection --> endNode
        scene --> endNode
        health --> endNode
        dispatch --> endNode
        production --> endNode
        knowledge --> endNode
    end
    main -.->|要图时 chart_file| echarts
    alarm -->|否| startNode
    who -->|固定 id| device
    who -->|固定 id| alarmAgent
    who -->|固定 id| inspection
    who -->|固定 id| scene
    who -->|固定 id| health
    who -->|固定 id| dispatch
    who -->|固定 id| production
    who -->|固定 id| knowledge
```

| 执行器 | 范围 |
| --- | --- |
| `device-agent` | 设备台账、产品型号、设备组、采集和运行在线记录 |
| `alarm-agent` | 设备告警记录、告警等级和条数 |
| `inspection-agent` | 巡检任务、计划、记录、模板、项目和人员 |
| `scene-agent` | 场景树、组态画面和网关连接 |
| `health-agent` | 设备健康得分、健康等级和评分模板 |
| `dispatch-agent` | 主生产计划、生产订单和生产流程 |
| `production-agent` | 产线、工艺、原料、BOM 和工序仿真 |
| `knowledge-agent` | 只检索知识库 |

门户工具来自本目录 `portal-apis.tsv`，可用 `PORTAL_APIS_TSV` 换成别的文件。另外挂着汇总、巡检记录和知识库工具。汇总工具名用下划线，例如 `device_data_summary`。

告警分析不进主图。它查门户告警分页，一页最多 50 行，数字只用这些行。只读 SQL 不参与。领域代理要图时调用 `chart_file`，回答末尾追加 `echarts` 代码块。告警分析把进度、说明、指标、表、图和文件放进 `blocks`，回答里同时写 `echarts` 和 `omes-blocks`。文件记入会话的 `file_object`，下载校验操作人。

工具包在 `app/toolkits`。查询、分组和 ECharts 由告警分析直接调函数。Excel、PDF、Word、PPT 和 PNG 装在 ToolNode 上，告警分析只提交工具调用，由 ToolNode 写文件。这批工具不交给上面 8 个代理，主图也不调用它。对话模型仍是本地 `qwen3.5:4b`。

| 包 | 作用 |
| --- | --- |
| `database` | 只读 SQL。SQLGlot 先检查，再交给 SQLAlchemy。拒绝写入、采集表和口令相关的表。只在 ToolNode 里，告警回答不走它 |
| `analyze` | Pandas 分组计数，并用四分位距标出异常点。告警分析直接调，ToolNode 里也有 |
| `chart` | `generate_echarts` 调用 `app/chart.py` 生成 option。`chart_file` 也调这个函数。PNG 由 ToolNode 上的 `generate_matplotlib` 写入指定路径 |
| `document` | Excel、PDF、Word、PPT 都在 ToolNode 上。告警分析提交调用，文件写入会话目录的 `files`，并记入 `file_object` |
| `reader` | 按路径读 xlsx、pdf、docx。解析仍用知识库原来的函数。上传入库走 `read_file` |

多轮带入模型的历史是最近 6 条，每条 1500 字。消息接近 4000 token 时，更早的一段由 `SummarizationMiddleware` 压成摘要，最近 4 条保持原文。请求带 `num_ctx: 16384`。思考内容不回灌到下一轮。流式事件名是 `session`、`status`、`thought`、`answer`、`final`、`done`，失败时是 `error`。路由时的思考走 `thought`，不单独推执行器 id。

管理端聊天窗走 CopilotKit。浏览器访问 `/inspection/ai/copilotkit`，仍由网关转到本服务。`default` 仍走上面的分流；其余执行器 id 跳过 route，直接进入对应节点。会话 id 与原来的 `sessionId` 是同一条记录。

## 状态与配置

会话标题和操作人写在本目录 `data/sessions.db`。对话内容用 LangGraph 的 `PostgresSaver`，一个会话一条线程。连接读仓库 `config/ai.properties` 里的 `db_host`、`db_schema`、`db_username`、`db_password`，和其它模块同一个库。

知识库向量默认在 Qdrant 集合 `omes_inspection_kb_langgraph`，读写用 LangChain 的 `QdrantVectorStore`。文档列表在同一份 `data/sessions.db` 的 `knowledge_doc`，重启后还在。更早直接写入的向量是扁平 payload，需要重新入库才能被检索到。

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
