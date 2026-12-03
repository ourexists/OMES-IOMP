import request, { get, post } from '@/api/request'
import { OAUTH_CLIENT, STORAGE_KEYS } from '@/config'
import { gatewayApiPath } from '@/config/gateway'
import { getItem } from '@/utils/storage'

const AI_TIMEOUT = 120000

export interface AiSession {
  sessionId: string
  title: string
  operatorId?: string
  createdAt?: string
  updatedAt?: string
  archived?: boolean
}

export function fetchAiSessions() {
  return get<AiSession[]>('/inspection/ai/agent/multi-chat/session/list')
}

export async function fetchCopilotThreads(includeArchived = false) {
  const params = new URLSearchParams({ agentId: 'default' })
  if (includeArchived) params.set('includeArchived', 'true')
  const response = await fetch(`${copilotRuntimeUrl()}/threads?${params}`, {
    headers: aiRequestHeaders(),
  })
  if (!response.ok) {
    throw new Error(`list threads failed: ${response.status}`)
  }
  const data = await response.json()
  const threads = Array.isArray(data?.threads) ? data.threads : []
  return threads.map((item: { id: string; name?: string; createdAt?: string; updatedAt?: string; archived?: boolean }) => ({
    sessionId: item.id,
    title: item.name || '',
    createdAt: item.createdAt,
    updatedAt: item.updatedAt,
    archived: !!item.archived,
  })) as AiSession[]
}

async function mutateThread(sessionId: string, method: string, path: string, body: Record<string, unknown>) {
  const response = await fetch(`${copilotRuntimeUrl()}${path}`, {
    method,
    headers: aiRequestHeaders(),
    body: JSON.stringify({ agentId: 'default', ...body }),
  })
  if (!response.ok) {
    throw new Error(`${method} ${path} failed: ${response.status}`)
  }
}

export function deleteAiSession(sessionId: string) {
  return mutateThread(sessionId, 'DELETE', `/threads/${encodeURIComponent(sessionId)}`, {})
}

export function renameAiSession(sessionId: string, name: string) {
  return mutateThread(sessionId, 'PATCH', `/threads/${encodeURIComponent(sessionId)}`, { name })
}

export function archiveAiSession(sessionId: string) {
  return mutateThread(sessionId, 'POST', `/threads/${encodeURIComponent(sessionId)}/archive`, {})
}

export function unarchiveAiSession(sessionId: string) {
  return mutateThread(sessionId, 'PATCH', `/threads/${encodeURIComponent(sessionId)}`, { archived: false })
}

export function aiRequestHeaders(): Record<string, string> {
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

export function copilotRuntimeUrl(): string {
  return gatewayApiPath('/inspection/ai/copilotkit')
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

