# omes-iomp-ai-langgraph

巡检对话和知识库服务，用 Python 和 LangGraph 编排。浏览器经 SAS 访问 `/inspection/ai/**`，网关默认转到 `http://127.0.0.1:10012`（`OMES_AI_URL`）。管理端菜单是「AI助手」和「AI知识库」。本模块不进 Maven。

接口文档在 http://127.0.0.1:10012/docs 。分组为对话编排和知识库，外层是 `code`、`msg`、`data`。

## 目录

| 目录 | 职责 |
| --- | --- |
| `app/main.py` | HTTP 入口。对话、文件下载、知识库和 CopilotKit |
| `app/chat` | 一轮对话、会话记录、长期事实和 CopilotKit |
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
| `reader` | 对话附件经 ToolNode 的 `read_text`、`read_excel`、`read_pdf`、`read_word` 解读。解析函数仍在知识库。知识库入库走 `read_file` |

多轮怎么记、怎么带回，见下一节。请求带 `num_ctx: 16384`。流式事件名是 `session`、`status`、`thought`、`answer`、`final`、`done`，失败时是 `error`。路由时的思考走 `thought`，不单独推执行器 id。

## 记忆

短期只活在这一次请求里。长期原文在 checkpoint。长期提纯是另一条写入：从本轮问题和回答里筛出稳定事实，再按权重带回。知识库不在这张图里。

```mermaid
flowchart TD
    ask[本轮问题] --> readCk[读取 checkpoint 原文]
    readCk --> shortMem[短期窗口：最近 6 条，每条截断]
    shortMem --> which{告警分析}
    which -->|是| alarm[告警分析]
    which -->|否| bring[拼入提纯结果，最多 3 条]
    bring --> react[主图 ReAct]
    react --> squeeze[短期摘要：接近 4000 token，保留最近 4 条]
    squeeze --> saveMain[原文写入 checkpoint]
    alarm --> saveAlarm[原文写入 checkpoint]
    saveMain --> ck[(checkpoints)]
    saveAlarm --> ck
    ck --> readCk

    saveMain --> raw[提纯输入：本轮问题 + 回答]
    raw --> sieve{筛}
    sieve -->|留下| kept[偏好、职责、设备或车间归属，最多 3 条]
    sieve -->|丢弃| gone[查询步骤、当次数字、告警条数、文件内容]
    kept --> shape[结构化一行：种类、正文不超过 80 字、重要度、向量]
    shape --> dedup[同一操作人、相同正文只留一行]
    dedup --> facts[(ai.operator_fact)]
    facts --> score["加权带回：余弦 × 重要度 × 衰减"]
    score --> bring
```

窗口从 checkpoint 取该会话的消息，只留最近 6 条。普通消息截到 1500 字，带文件标记的保留一段摘录。思考不进入下一轮。主图里的摘要不写回 checkpoint。

### 长期记忆的一轮交互

长期记忆记的是这个操作人以后还用得上的事实，存在 `ai.operator_fact`。会话原文仍在 checkpoint，界面回放读那里。筛事实的不是嵌入模型，也不是 LangGraph。`ChatService` 先让对话模型回答，回答落库后再用同一次对话模型按提示词提纯。嵌入模型（默认 `granite-embedding:278m`）只把一段文字变成向量。代码在 `app/chat/service.py` 和 `app/chat/facts.py`。

普通对话和流式走同一条。CopilotKit 也进 `iterate`。告警分析不带回、不提纯。指定了执行器 id 时仍带回；这句话若同时被判成告警分析，回答后不提纯。召回和提纯只用用户打出来的那句，附件正文只进主图和 checkpoint。

```mermaid
sequenceDiagram
    participant S as ChatService
    participant K as checkpoint
    participant E as 嵌入模型
    participant F as ai.operator_fact
    participant C as 对话模型

    S->>K: 读取该会话原文
    Note over S: 留下最近 6 条，本轮原始问题接在后面
    S->>E: 嵌入本轮问题
    E-->>S: 问题向量
    S->>F: 取出该操作人尚未遗忘的事实
    Note over S: 打分后取最多 3 条，作为会话第一条系统消息
    S->>C: 主图 ReAct
    C-->>S: 最终回答
    S->>K: 写入原始问题、思考、最终回答，并更新这一条记忆
    S->>C: 提纯提示词 + 本轮问题 + 最终回答
    C-->>S: JSON 事实，或空数组
    S->>E: 嵌入每条留下的正文
    E-->>S: 正文向量
    S->>F: 插入新行，相同正文保持原行
```

带回在送进主图之前。嵌入模型把本轮问题变成向量。嵌不出来，这一轮就不换事实；会话里若已有上一条记忆，窗口仍带着它。取出当前操作人 `forgotten_at` 为空的全部事实，在进程里打分，不用向量索引。余弦低于 0.25 的去掉。分数是余弦 × 重要度 × 衰减。衰减按 `created_at`，半衰期 30 天（`AI_FACT_HALF_LIFE_DAYS`），到期权重剩一半。`pinned` 为真的行权重保持 1。`last_used_at` 只记下实际拼进去的行，不参与衰减。取得分最高的 3 条，写成会话开头的一条系统消息，开头是「长期记忆（供参考，不要原样复述）」。6 条窗口裁掉旧对话时，这条系统消息留着。用户原话仍单独入库。这条记忆同时记在 checkpoint 里，角色是 `memory`，界面放在思考区。下一轮组历史时把它放回第一条。同一会话只保留最新一条。

主图回答结束后，先把原始问题、思考和最终回答写入 checkpoint，再提纯。流式的 `final` 也在提纯之后才发出，用户会多等一次对话模型。提纯失败、返回空数组或嵌不出向量，已生成的回答不变。

提纯的输入是本轮问题和最终回答，各截到 1500 字。思考和当轮摘要不参与。提示词是：

```text
从这一轮抽出可跨会话使用的事实，最多 3 条。
只保留稳定偏好、职责、设备或车间归属。不要保留查询步骤、当次统计数字、告警条数和文件内容。
没有就输出 []。只输出 JSON 数组，元素为 {"text":"不超过80字","kind":"fact或preference","importance":0到1的小数}。
```

留下什么由对话模型按这三句决定。代码只检查它返回的 JSON：正文短于 2 字丢掉，长于 80 字截断；种类不是 `fact` 或 `preference` 就记成 `fact`；重要度夹到 0 到 1；最多 3 条。置信度固定写成 0.7，打分不用它。来源会话记在 `session_id`，没有外键。然后嵌入模型把正文写成 `double precision[]`，这一条嵌不出来就不入库。同一操作人、尚未遗忘、正文哈希相同的行已经在表里，就保持原行，不改 `created_at`。

删会话删的是这条 checkpoint。事实留下，来源 `session_id` 可以悬空。没有定时清理。`forgotten_at` 和 `pinned` 列在表上，当前没有接口去写它们。只读 SQL 不能查 schema `ai` 和表 `operator_fact`。操作人隔离靠带回时的 `operator_id` 条件。

管理端聊天窗走 CopilotKit。浏览器访问 `/inspection/ai/copilotkit`，仍由网关转到本服务。`default` 仍走上面的分流；其余执行器 id 跳过 route，直接进入对应节点。会话 id 与原来的 `sessionId` 是同一条记录。

## 状态与配置

AI 自己的表在库 `omes_ai`（`config/ai.properties` 的 `ai_db_name`）：知识库、会话、LangGraph checkpoint 和 `ai.operator_fact`。进程启动时如果这个库不存在，会用同一台 PostgreSQL 的账号连到维护库 `postgres` 建出来。不会把业务库 `omes` 里的旧表迁过去，也不会在业务库里建表。只读 SQL 仍查询业务库 `omes`（`db_schema`）。连接仍读 `db_host`、`db_username`、`db_password`。Ollama 地址、对话模型和向量模型先读同一文件的 `ollama_base_url`、`ollama_chat_model`、`ollama_embed_model`，门户地址读 `portal_base_url`。管理端「AI配置」写在业务库 `t_system_config`（`config_key=ai`）。下一轮对话或知识问答会用其中的非空项覆盖文件，数据库连接仍只认文件。导出的 Excel 等文件仍在本目录 `data/files`。

知识库向量写在 `omes_ai` 的 `knowledge_chunk`，用 pgvector 做余弦检索。文档列表在 `knowledge_doc`，重启后还在。换了向量模型、维度对不上时，删掉 `omes_ai` 里的 `knowledge_chunk` 再重新入库。

| 变量 | 用途 | 未设置时 |
| --- | --- | --- |
| `SPRING_AI_OPENAI_API_KEY` 或 `DMR_API_KEY` | 模型密钥 | `docker` |
| `ollama_base_url`，或环境变量 `SPRING_AI_OPENAI_BASE_URL`、`DMR_BASE_URL` | OpenAI 兼容地址 | 文件未写时 `http://localhost:11434/v1` |
| `ollama_chat_model` | 对话模型 | 文件未写时 `qwen3.5:4b` |
| `ollama_embed_model` | 向量模型 | 文件未写时 `granite-embedding:278m` |
| `portal_base_url` | 门户（Admin） | 文件未写时 `http://127.0.0.1:10010` |
| `PORTAL_APIS_TSV` | 门户接口目录 | 本目录 `portal-apis.tsv` |
| `OMES_INTERNAL_SERVICE_KEY` | 与 SAS、Admin 一致的内部密钥 | 与网关默认值相同 |
| `ai_db_name` | AI 库名。知识库、会话、checkpoint、操作人事实 | `omes_ai` |
| `AI_SCORE_MIN` | 知识检索余弦相似度下限 | `0.35` |
| `AGENT_VECTOR_PROVIDER` | 知识库向量 | `postgres`；设为 `memory` 时向量只留在进程内存，表仍在 AI 库 |
| `AI_FACT_HALF_LIFE_DAYS` | 事实半衰期（天） | `30` |

## Docker

镜像是 [docker/ai/Dockerfile](../docker/ai/Dockerfile)。`.\docker\docker.ps1 up` 会带上本服务。数据库主机、账号、Ollama 地址和门户地址读仓库 `config/ai.properties`（容器里是挂载的 `/config/ai.properties`），与 Admin、SAS 一样使用其中的 `db_host`，模型地址用 `ollama_base_url`，对话和向量模型用 `ollama_chat_model`、`ollama_embed_model`，门户用 `portal_base_url`。Compose 只创建业务库 `omes`，不另起 Postgres。AI 进程在同一台数据库上自己创建 `omes_ai`。SAS 在 Compose 里把 `OMES_AI_URL` 设为 `http://ai:10012`。单独构建见 [docker 部署模块](../docker/README.md)。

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
