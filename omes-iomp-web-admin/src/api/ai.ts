import { message } from 'ant-design-vue'
import request, { get, post } from '@/api/request'
import { OAUTH_CLIENT, STORAGE_KEYS } from '@/config'
import { shouldAppendLang } from '@/config/api-path'
import { gatewayApiPath } from '@/config/gateway'
import { i18n } from '@/i18n'
import { getItem } from '@/utils/storage'

const AI_TIMEOUT = 120000

export interface AiSession {
  sessionId: string
  title: string
  operatorId?: string
  createdAt?: string
  updatedAt?: string
}

export interface AiMessage {
  id: string
  sessionId: string
  role: string
  content: string
  createdAt?: string
}

export function fetchAiSessions() {
  return get<AiSession[]>('/inspection/ai/agent/multi-chat/session/list')
}

export function createAiSession(title?: string) {
  return post<{ sessionId: string }>(
    '/inspection/ai/agent/multi-chat/session/create',
    { title: title || '' },
  )
}

export function deleteAiSession(sessionId: string) {
  return post<{ deleted: boolean }>(
    `/inspection/ai/agent/multi-chat/session/delete?sessionId=${encodeURIComponent(sessionId)}`,
  )
}

export function fetchAiMessages(sessionId: string) {
  return get<AiMessage[]>('/inspection/ai/agent/multi-chat/session/messages', { sessionId })
}

export interface AiStreamHandlers {
  onSession?: (sessionId: string) => void
  onStatus?: (phase: string) => void
  onThought?: (text: string) => void
  onAnswer?: (text: string) => void
  onFinal?: (finalAnswer: string, thought: string) => void
}

function streamHeaders(): Record<string, string> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    Accept: 'text/event-stream',
    'x-era-platform': OAUTH_CLIENT.platform,
    'x-route-tenant': String(OAUTH_CLIENT.tenantId),
  }
  const token = getItem(STORAGE_KEYS.token)
  if (token) {
    const raw = token.trim()
    headers.Authorization = /^bearer\s+/i.test(raw) ? raw.replace(/^bearer\s+/i, 'Bearer ') : `Bearer ${raw}`
  }
  return headers
}

function streamUrl(path: string): string {
  const lang = getItem(STORAGE_KEYS.language) || 'zh'
  const withLang = shouldAppendLang(path) ? `${path}?lang=${encodeURIComponent(lang)}` : path
  return gatewayApiPath(withLang)
}

function failStream(text: string): never {
  const { te } = i18n.global
  const fallback = te('aiPage.sendFailed') ? i18n.global.t('aiPage.sendFailed') : '发送失败'
  message.error(text || fallback)
  throw new Error(text || fallback)
}

/** POST SSE. Each event is one snapshot of the thinking text or the answer so far. */
export async function streamAiChat(text: string, sessionId: string | undefined, handlers: AiStreamHandlers) {
  let response: Response
  try {
    response = await fetch(streamUrl('/inspection/ai/agent/multi-chat/stream'), {
      method: 'POST',
      headers: streamHeaders(),
      body: JSON.stringify({ message: text, sessionId, history: [] }),
    })
  } catch {
    failStream('')
  }
  if (!response.ok || !response.body) {
    let detail = ''
    try {
      const payload = await response.json() as { msg?: string; message?: string }
      detail = payload.msg || payload.message || ''
    } catch {
      detail = ''
    }
    failStream(detail)
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let settled = false
  while (true) {
    const { value, done } = await reader.read()
    if (done) {
      break
    }
    buffer += decoder.decode(value, { stream: true })
    buffer = buffer.replace(/\r\n/g, '\n')
    const chunks = buffer.split('\n\n')
    buffer = chunks.pop() || ''
    for (const chunk of chunks) {
      settled = applySse(chunk, handlers) || settled
    }
  }
  if (buffer.trim()) {
    settled = applySse(buffer, handlers) || settled
  }
  if (!settled) {
    failStream('')
  }
}

function applySse(raw: string, handlers: AiStreamHandlers): boolean {
  let event = 'message'
  const dataLines: string[] = []
  for (const line of raw.split('\n')) {
    if (line.startsWith('event:')) {
      event = line.slice(6).trim()
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).replace(/^ /, ''))
    }
  }
  if (!dataLines.length) {
    return false
  }
  let data: Record<string, unknown> = {}
  try {
    data = JSON.parse(dataLines.join('\n')) as Record<string, unknown>
  } catch {
    return false
  }
  const text = (key: string) => (data[key] == null ? '' : String(data[key]))
  if (event === 'session') {
    handlers.onSession?.(text('sessionId'))
  } else if (event === 'status') {
    handlers.onStatus?.(text('phase'))
  } else if (event === 'thought') {
    handlers.onThought?.(text('text'))
  } else if (event === 'answer') {
    handlers.onAnswer?.(text('text'))
  } else if (event === 'final') {
    handlers.onFinal?.(text('finalAnswer'), text('thought'))
    return true
  } else if (event === 'error') {
    failStream(text('message'))
  } else if (event === 'done') {
    return true
  }
  return false
}

export interface KnowledgeDocument {
  id: string
  title: string
  category: string
  source: string
  chunkCount: number
  createdAt: number
  preview?: string
}

export interface KnowledgeHit {
  docId?: string
  title?: string
  text: string
  score?: number
}

export function fetchKnowledgeDocuments() {
  return get<{ documents: KnowledgeDocument[]; provider?: string }>(
    '/inspection/ai/knowledge/documents',
  )
}

export function deleteKnowledgeDocument(docId: string) {
  return post<{ deleted: boolean }>(
    `/inspection/ai/knowledge/documents/delete?docId=${encodeURIComponent(docId)}`,
  )
}

export function reindexAiKnowledge(limit?: number) {
  return post<{ indexed: number; provider?: string }>(
    '/inspection/ai/knowledge/reindex',
    limit && limit > 0 ? { limit } : {},
    { timeout: AI_TIMEOUT },
  )
}

export function extractAiKnowledge(file: File) {
  const form = new FormData()
  form.append('file', file)
  return request
    .post<{ text: string; title?: string }>('/inspection/ai/knowledge/extract', form, {
      timeout: AI_TIMEOUT,
    })
    .then(({ data }) => data)
}

export function ingestAiKnowledge(payload: {
  knowledgeType: string
  category?: string
  sourceName?: string
  textContent?: string
  structuredContent?: string
}) {
  return post<{ ingested: number; provider?: string }>(
    '/inspection/ai/knowledge/ingest',
    payload,
    { timeout: AI_TIMEOUT },
  )
}

export function askAiKnowledge(question: string, topK?: number) {
  return post<{ answer: string; references?: KnowledgeHit[] }>(
    '/inspection/ai/knowledge/ask',
    { question, topK: topK && topK > 0 ? topK : undefined },
    { timeout: AI_TIMEOUT },
  )
}

