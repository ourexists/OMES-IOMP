# omes-iomp-ai

AI 编排与工具调用服务，默认端口 `10011`，主类 `com.ourexists.omes.App`。公共环境和本地配置见 [项目总览](../readme.md)。原 `deploy/` 下中英文部署说明合并到本文，环境变量模板继续保留。

## 构建与启动

在仓库根目录执行：

```bash
mvn -pl omes-iomp-ai -am clean package -DskipTests
java -jar omes-iomp-ai/target/omes-iomp-ai-1.0.1-SNAPSHOT.jar
```

运行前准备根目录 `config/config.properties` 和认证配置，配置 PostgreSQL、Redis，以及实际使用的模型服务。默认向量后端为 Qdrant；使用该后端时还需可访问的 Qdrant 实例。AI 通过 `AI_PORTAL_BASE_URL` 调用 Admin 工具接口。

## 配置入口

| 文件 | 用途 |
| --- | --- |
| [application.yml](src/main/resources/application.yml) | 服务、Redis、模型和向量库配置及默认值 |
| [application-db-postgres.yml](src/main/resources/application-db-postgres.yml) | PostgreSQL 数据源 |
| [.env.example](.env.example) | 环境变量示例 |
| [env.prod.example](deploy/env.prod.example) | 英文注释的生产变量模板 |
| [env.prod.zh-CN.example](deploy/env.prod.zh-CN.example) | 中文注释的生产变量模板 |

模板供部署工具注入环境变量，直接运行 JAR 不会自动读取 `.env` 文件。

## 编排与模型

执行器在 `InspectionOrchestrator` 里用 Spring AI Alibaba 的 `ReactAgent.builder()` 组装，再交给 `LlmRoutingAgent` 按各执行器的 `description` 选择一个。工具只查询 Admin 已有接口，不改档案、不派工、不下发控制。当前执行器：

| 执行器 | 查询 |
| --- | --- |
| `device-agent` | 设备台账，以及在线、离线、运行、停止、告警数量 |
| `alarm-agent` | 设备告警记录 |
| `inspection-agent` | 巡检任务、计划和记录 |
| `scene-agent` | 场景树和网关连接 |
| `health-agent` | 设备健康得分和评分模板 |
| `dispatch-agent` | 主生产计划和生产订单 |
| `production-agent` | 产线、原料和 BOM |
| `ops-agent` | 站内消息、同步事务和定时任务 |
| `knowledge-agent` | 点检知识库检索；只有用户明确要求保存时才入库 |

单个执行器的结果由框架直接返回。模型和连接使用 Spring AI 配置 `spring.ai.openai.*`。

本地默认走 Ollama 的 OpenAI 兼容接口：`http://localhost:11434/v1`。要换端点时设置 `SPRING_AI_OPENAI_API_KEY`、`SPRING_AI_OPENAI_BASE_URL`、`SPRING_AI_OPENAI_CHAT_MODEL`、`SPRING_AI_OPENAI_EMBEDDING_MODEL`，这些环境变量会覆盖 yml。`DMR_BASE_URL` 仍可覆盖 yml 里的默认地址。

## 部署变量

| 变量 | 用途 / 默认值 |
| --- | --- |
| `REDIS_HOST`、`REDIS_PORT` | 会话与缓存，默认 `127.0.0.1:6379` |
| `AI_PORTAL_BASE_URL` | Admin 地址，默认 `http://127.0.0.1:10010` |
| `AI_AGENT_PORTAL_PROXY_ENABLED` | 门户代理开关，默认 `true` |
| `AGENT_VECTOR_PROVIDER` | 默认 `qdrant` |
| `QDRANT_HOST`、`QDRANT_PORT` | 默认 `localhost:6334` |
| `QDRANT_COLLECTION` | 默认 `omes_inspection_kb` |
| `QDRANT_API_KEY`、`QDRANT_USE_TLS` | 向量库鉴权与 TLS，TLS 默认 `false` |
| `SPRING_AI_OPENAI_API_KEY`、`SPRING_AI_OPENAI_BASE_URL` | 覆盖 `spring.ai.openai` 的密钥和地址 |
| `SPRING_AI_OPENAI_CHAT_MODEL`、`SPRING_AI_OPENAI_EMBEDDING_MODEL` | 对话模型和向量模型 |
| `DMR_API_KEY`、`DMR_BASE_URL`、`DMR_CHAT_MODEL`、`DMR_EMBED_MODEL` | 未设置 Spring AI 变量时的本地默认值 |
| `AI_AGENT_SESSION_SHORT_TERM_TTL_MINUTES` | 短期会话保留时间，默认 120 分钟 |

部署时核对 `spring.ai.openai` 的地址和密钥是否对应，以及 PostgreSQL、Redis、向量库和 Admin 是否可达。
