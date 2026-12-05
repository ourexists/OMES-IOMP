# Compose / IDEA：Build context = 仓库根目录
# 数据库、Ollama 地址、模型名和门户地址读挂载的 /config/ai.properties

FROM python:3.12-slim-bookworm

WORKDIR /app

COPY omes-iomp-ai-langgraph/requirements.txt /app/requirements.txt
# psycopg 默认不带 libpq，slim 镜像用 binary 轮子
RUN pip install --no-cache-dir --disable-pip-version-check -r /app/requirements.txt "psycopg[binary]" \
    && pip uninstall -y pytest

COPY omes-iomp-ai-langgraph/app /app/app
COPY omes-iomp-ai-langgraph/portal-apis.tsv /app/portal-apis.tsv

ENV PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai

EXPOSE 10012

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=5 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:10012/openapi.json')"]

CMD ["python", "-m", "uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "10012"]
