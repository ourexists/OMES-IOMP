const FENCE = /```echarts\s*\n([\s\S]*?)```/g

export function echartsOptions(content: unknown): Record<string, unknown>[] {
  const options: Record<string, unknown>[] = []
  for (const match of textOf(content).matchAll(FENCE)) {
    try {
      const option = JSON.parse(match[1])
      if (option && typeof option === 'object' && !Array.isArray(option)) options.push(option)
    } catch {
      // A fence still streaming in is not a chart yet.
    }
  }
  return options
}

export function chartFileName(option: Record<string, unknown>): string {
  const title = option.title
  const text = title && typeof title === 'object' && 'text' in title
    ? String((title as { text?: unknown }).text || '')
    : ''
  const name = text.replace(/[\\/:*?"<>|\s]+/g, '_').replace(/^[._]+|[._]+$/g, '')
  return `${(name || 'chart').slice(0, 40)}.png`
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
