export interface AiBlock {
  type: string
  content?: string
  items?: { label?: string; value?: string | number }[] | string[]
  columns?: string[]
  rows?: (string | number)[][]
  fileId?: string
  name?: string
  format?: string
  size?: number
  downloadUrl?: string
}

const BLOCKS = /```omes-blocks\s*\n([\s\S]*?)```/
const CONTEXT_NOTE = 'Here is a summary of the conversation to date:'
// shortcut: the saved summary is English and the answer continues at the first CJK run; upgrade when summaries are written in Chinese
const CJK = /[\u3400-\u9fff]/

export function splitContextSummary(content: string): { note: string; answer: string } {
  const start = content.indexOf(CONTEXT_NOTE)
  if (start < 0 || content.slice(0, start).trim() || !content.slice(start).includes('SESSION INTENT')) {
    return { note: '', answer: content }
  }
  const body = content.slice(start)
  const cut = body.search(CJK)
  const note = (cut < 0 ? body : body.slice(0, cut)).replace(CONTEXT_NOTE, '').replace(/^#{1,6}\s+/gm, '').trim()
  const answer = cut < 0 ? '' : body.slice(cut).trim()
  return { note, answer }
}

export function messageBlocks(content: unknown): AiBlock[] {
  const match = textOf(content).match(BLOCKS)
  if (!match) return []
  try {
    const payload = JSON.parse(match[1]) as { blocks?: AiBlock[] }
    return Array.isArray(payload.blocks) ? payload.blocks : []
  } catch {
    return []
  }
}

function textOf(content: unknown): string {
  if (typeof content === 'string') return content
  if (!Array.isArray(content)) return ''
  return content.map((part) => {
    if (typeof part === 'string') return part
    if (part && typeof part === 'object' && 'text' in part) return String((part as { text?: unknown }).text || '')
    return ''
  }).join('')
}

export function userMessageView(content: unknown): { text: string; files: string[] } {
  if (Array.isArray(content)) {
    const texts: string[] = []
    const files: string[] = []
    for (const part of content) {
      if (typeof part === 'string') {
        if (part.trim()) texts.push(part)
        continue
      }
      if (!part || typeof part !== 'object') continue
      const item = part as { type?: string; text?: string; metadata?: { filename?: string } }
      if (item.type === 'text' && item.text?.trim()) texts.push(item.text)
      else if (item.type && item.type !== 'text') files.push(item.metadata?.filename || '附件')
    }
    return { text: texts.join('\n').trim(), files }
  }
  const raw = typeof content === 'string' ? content.trim() : ''
  const files: string[] = []
  const text = raw.replace(/(?:^|\n\n)\[文件 ([^\n\]]+)\][\s\S]*?(?=\n\n\[文件 |$)/g, (_match, name: string) => {
    files.push(name)
    return ''
  }).trim()
  return { text, files }
}
