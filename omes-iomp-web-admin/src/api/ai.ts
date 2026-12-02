import request, { get, post } from '@/api/request'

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

export interface AiNodeReply {
  agentName?: string
  role?: string
  content?: string
}

export interface AiChatResponse {
  finalAnswer?: string
  nodeReplies?: AiNodeReply[]
  usedAgents?: string[]
  sessionId?: string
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

export function sendAiChat(message: string, sessionId?: string) {
  return post<AiChatResponse>(
    '/inspection/ai/agent/multi-chat',
    { message, sessionId, history: [] },
    { timeout: AI_TIMEOUT },
  )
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

