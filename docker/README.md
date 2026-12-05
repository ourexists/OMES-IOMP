# Docker 部署模块

集中维护本仓库已有的 Docker 构建与部署文件，不参与 Maven reactor。平台环境要求见 [项目总览](../readme.md)。

## 目录

| 文件 | 用途 |
| --- | --- |
| [docker-compose.yml](docker-compose.yml) | PostgreSQL、Redis、RabbitMQ，以及 app profile 下的 Admin、AI、SAS、Web、Mock |
| [docker.ps1](docker.ps1) / [docker.sh](docker.sh) | Windows / Bash 构建、启动、停止入口 |
| [.env.example](.env) | Compose 环境变量模板 |
| [admin/Dockerfile](admin/Dockerfile) | Admin JAR 镜像 |
| [sas/Dockerfile](sas/Dockerfile) | SAS JAR 镜像 |
| [ai/Dockerfile](ai/Dockerfile) | AI 服务镜像 |
| [web/Dockerfile](web/Dockerfile) | Web 静态站点镜像 |
| [mock/Dockerfile](mock/Dockerfile) | 模拟设备 MQTT 发送镜像 |
| [web/nginx.conf](web/nginx.conf) | SPA 路由和 SAS 反向代理 |

每个 Dockerfile 旁的 `Dockerfile.dockerignore` 限定构建上下文中的文件。镜像统一使用仓库根目录作为 context，只发送对应 JAR、Python 源码、dist 或 Nginx 配置。

## 使用

在仓库根目录执行：

```powershell
.\docker\docker.ps1 build
.\docker\docker.ps1 up infra
.\docker\docker.ps1 up
.\docker\docker.ps1 down

# 已有 JAR / dist 时跳过对应构建步骤
.\docker\docker.ps1 build -SkipMaven -SkipWeb
```

```bash
bash docker/docker.sh build
bash docker/docker.sh up infra
bash docker/docker.sh up
bash docker/docker.sh down
SKIP_MVN=1 SKIP_WEB=1 bash docker/docker.sh build
```

脚本根据自身路径定位仓库，可从其他工作目录通过完整路径调用。首次使用且根目录 `.env` 不存在时，从本目录模板复制；已有 `.env` 保持不变。Admin、SAS 挂载根目录 `config/` 到容器 `/app/config`，业务配置分别读 `admin.properties` / `sas.properties`。内存参数来自 `.env` 的 `ADMIN_JAVA_OPTS` / `SAS_JAVA_OPTS`，Compose 写入 `JAVA_TOOL_OPTIONS`，由 JVM 直接读取。AI 把同一目录挂到 `/config`，读 `ai.properties`。

`docker/` 和 shell 脚本在仓库里固定为 LF。Windows 检出或把目录拷到 Linux 时如果带上 CRLF，容器里的 shell、健康检查和 Nginx 会把行尾的 `\r` 当成语法错误。

`build` 先用 Maven 构建 Admin、SAS 和 Mock，再在仓库内 `omes-iomp-web-admin` 安装依赖并构建 `dist/`，最后构建镜像。前端构建使用空 `VITE_SAS_BASE_URL` 以支持同源代理；该步骤只运行 Vite，不包含类型检查。后端需要可用的 Era 依赖。跳过构建时，每个后端 target 目录必须有且仅有一个匹配的 JAR，前端需已有 `dist/index.html`。

## 直接使用 Compose / Docker

在仓库根目录执行，提前准备 `.env`：

```bash
docker compose --env-file .env -f docker/docker-compose.yml config --quiet
docker compose --env-file .env -f docker/docker-compose.yml --profile app build
docker compose --env-file .env -f docker/docker-compose.yml --profile app up -d
docker compose --env-file .env -f docker/docker-compose.yml --profile app down

# 单独构建镜像，最后的点代表仓库根目录
docker build -f docker/admin/Dockerfile -t omes-admin:local .
docker build -f docker/sas/Dockerfile -t omes-sas:local .
docker build -f docker/ai/Dockerfile -t omes-ai:local .
docker build -f docker/web/Dockerfile -t omes-web:local .
docker build -f docker/mock/Dockerfile -t omes-mock:local .
```

IDEA 的 `.run/` 配置已同步新路径，Dockerfile 构建 context 为仓库根目录。

## 网络与数据

默认端口为 Web 8080、SAS 9400、Admin 10010、AI 10012，具体映射以 Compose 和根目录 `.env` 为准。Mock 不监听端口，向宿主机 EMQX `1883` 发布（`OMES_MOCK_BROKER`，默认 `tcp://host.docker.internal:1883`）。`down` 不带 `--volumes`，保留数据库等命名卷。

Admin、SAS 通过 `host.docker.internal` 访问中间件与互相调用（见各服务 properties 中的 `db_*` / `REDIS_*` / `OMES_ADMIN_URL`），Web Nginx 通过 `host.docker.internal:9400` 访问 SAS。部署主机需支持该地址并开放对应端口；修改 SAS 宿主机映射端口时，同步调整 Nginx upstream。

AI 的数据库主机、账号、Ollama 地址和门户地址读挂载的 `config/ai.properties`（`db_host`、`ollama_base_url`、`portal_base_url`），与 Admin、SAS 一样走 `host.docker.internal`，不再用 Compose 网络里的 `postgres` 或 `admin` 主机名。知识库向量用这套 PostgreSQL 的 pgvector。SAS 的 `OMES_AI_URL` 在 Compose 里设为 `http://ai:10012`，容器内不再走 properties 里的 `127.0.0.1`。对话和向量走 `ollama_base_url`，模型名是同一文件里的 `ollama_chat_model`、`ollama_embed_model`。地址端口保持 11434，服务才会用 Ollama 原生客户端。Control 和 Flink 作业仍见各模块文档。

在线客服使用单独的 WuKongIM，编排在 [im/docker-compose.yml](im/docker-compose.yml)。在 `docker/im` 里执行 `docker compose up -d`。这边的 `down` 不会删除 WuKongIM 的卷。宿主机只监听 `127.0.0.1:5001`；Web Nginx 用 `/wkim/` 同源反代该地址。
