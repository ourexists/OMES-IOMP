export interface SystemConfigValue {
  baiduMapAk?: string
  ollamaBaseUrl?: string
  ollamaChatModel?: string
  ollamaEmbedModel?: string
  portalBaseUrl?: string
  topK?: number | null
  scoreMin?: number | null
  memoryWindow?: number | null
  factHalfLifeDays?: number | null
  maxMessageLength?: number | null
  maxHistory?: number | null
}

export interface SystemConfigRecord {
  id?: string
  configKey?: string
  config?: SystemConfigValue
}
