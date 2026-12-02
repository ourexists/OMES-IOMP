import { get, post } from '@/api/request'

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

export function reindexAiKnowledge(limit?: number) {
  return post<{ indexed: number; provider?: string }>(
    '/inspection/ai/knowledge/reindex',
    limit && limit > 0 ? { limit } : {},
    { timeout: AI_TIMEOUT },
  )
}

export function ingestAiKnowledge(payload: {
  knowledgeType: string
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
  return post<{ answer: string }>(
    '/inspection/ai/knowledge/ask',
    { question, topK: topK && topK > 0 ? topK : undefined },
    { timeout: AI_TIMEOUT },
  )
}
