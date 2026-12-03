#!/usr/bin/env bash
# Pull Docker Model Runner models used by omes-iomp-ai.
# Usage: bash docker/pull-models.sh
# Override: DMR_CHAT_MODEL=ai/qwen2.5 DMR_EMBED_MODEL=ai/qwen3-embedding bash docker/pull-models.sh
set -euo pipefail

chat_model="${DMR_CHAT_MODEL:-ai/qwen3}"
embed_model="${DMR_EMBED_MODEL:-ai/granite-embedding-multilingual}"

echo "==> docker model pull $chat_model"
docker model pull "$chat_model"
echo "==> docker model pull $embed_model"
docker model pull "$embed_model"
docker model ls
