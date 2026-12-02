# Pull Docker Model Runner models used by omes-iomp-ai.
# Usage: .\docker\pull-models.ps1
# Override: $env:DMR_CHAT_MODEL = "ai/qwen2.5"; $env:DMR_EMBED_MODEL = "ai/qwen3-embedding"

$ErrorActionPreference = "Stop"

$chatModel = if ($env:DMR_CHAT_MODEL) { $env:DMR_CHAT_MODEL } else { "ai/qwen3" }
$embedModel = if ($env:DMR_EMBED_MODEL) { $env:DMR_EMBED_MODEL } else { "ai/granite-embedding-multilingual" }

Write-Host "==> docker model pull $chatModel"
docker model pull $chatModel
if ($LASTEXITCODE -ne 0) { throw "docker model pull $chatModel failed" }

Write-Host "==> docker model pull $embedModel"
docker model pull $embedModel
if ($LASTEXITCODE -ne 0) { throw "docker model pull $embedModel failed" }

docker model ls
