# omes-iomp-ai-langgraph

和 [omes-iomp-ai](../omes-iomp-ai/README.md) 同一套对外接口，编排换成 Python + LangGraph。原来的 Java 服务留在 `10011`，这个服务默认 `10012`，用来对比同一问题在两套运行时上的回答。

接口仍是 `/inspection/ai/agent/**` 和 `/inspection/ai/knowledge/**`。管理端不用改。对比时只把 SAS 的 `OMES_AI_URL` 指到其中一个地址，然后问同一句话。

## 图

`route` 让模型只输出一个执行器 id，再走到对应节点。每个节点是 LangGraph 的 ReAct 代理，工具和 Java 版同一份 `portal-apis.tsv`，另外挂着同样的汇总、巡检记录和知识库工具。历史压缩用 LangChain 的 `SummarizationMiddleware`：消息接近 4000 token 时，更早的一段由框架压成摘要，最近 4 条保持原文。多轮带入模型的历史与 Java 相同：最近 6 条，每条 1500 字。请求带 `num_ctx: 16384`，思考内容不回灌到下一轮。流式输出不把路由过程推给浏览器，事件名仍是 `session`、`status`、`thought`、`answer`、`final`、`done`。

汇总工具在 OpenAI 兼容接口里把名字里的点换成下划线（`device_data_summary`），说明文字不变。

## 不共用的状态

会话标题和操作人写在本目录 `data/sessions.db`。对话内容用 LangGraph 的 `PostgresSaver`，连接直接读 `config/config.properties` 里的 `db_host`、`db_schema`、`db_username`、`db_password`，和其它模块同一个库。一个会话一条线程。知识库向量默认写到另一个 Qdrant 集合 `omes_inspection_kb_langgraph`，避免对比时互相覆盖。文档列表和 Java 一样只留在当前进程里。

模型地址沿用 `SPRING_AI_OPENAI_*`，没有时用 `DMR_*`。门户地址是 `AI_PORTAL_BASE_URL`。内部密钥是 `OMES_INTERNAL_SERVICE_KEY`，和 Java 默认值相同，网关可以直接转发。

## 启动

在 PowerShell 里进入本模块目录，依次执行。第一次需要建环境和装依赖，之后只执行最后一条。`create_app` 是工厂函数，最后一条必须带 `--factory`。

```powershell
cd E:\project\iot\omes\omes-iomp\omes-iomp-ai-langgraph
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --host 0.0.0.0 --port 10012
```


看到 `Uvicorn running on http://0.0.0.0:10012` 之后：

1. 打开 http://127.0.0.1:10012/docs 。这里是应用接口，分组为对话编排和知识库，外层是 `code`、`msg`、`data`。
2. 让管理端走这套服务时，先设 `OMES_AI_URL=http://127.0.0.1:10012`，再启动 SAS。
3. 设回 `OMES_AI_URL=http://127.0.0.1:10011` 并重启 SAS，请求回到原来的 Java 服务。Java 进程不用停。

按 `Ctrl+C` 停止。测试另开一个终端，在本目录执行 `.\.venv\Scripts\python.exe -m pytest`。
