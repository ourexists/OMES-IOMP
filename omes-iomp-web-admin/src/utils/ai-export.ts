import { echartsOptions } from './ai-chart.ts'
import { messageBlocks } from './ai-message.ts'

const MAX_ROWS = 500
const MAX_COLS = 20
const PAGE_W = 1240
const PAGE_H = 1754
const MARGIN = 72
const LINE = 36
const FONT = '24px "Microsoft YaHei", "PingFang SC", sans-serif'
const PDF_PAGES = 20
const PNG_PAGES = 5

const CRC_TABLE = (() => {
  const table = new Uint32Array(256)
  for (let n = 0; n < 256; n += 1) {
    let c = n
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    table[n] = c >>> 0
  }
  return table
})()

export function rowsFromAnswer(text: string): string[][] {
  const rows: string[][] = []
  for (const line of withoutCharts(text).replace(/\r\n/g, '\n').split('\n')) {
    const trimmed = line.trim()
    if (!trimmed) continue
    if (trimmed.startsWith('|') && trimmed.endsWith('|')) {
      const cells = trimmed.replace(/^\|/, '').replace(/\|$/, '').split('|').map((cell) => cell.trim()).slice(0, MAX_COLS)
      if (cells.length && cells.every((cell) => /^:?-{3,}:?$/.test(cell.replace(/\s/g, '')))) continue
      rows.push(cells)
    } else {
      rows.push([trimmed.slice(0, 2000)])
    }
    if (rows.length >= MAX_ROWS) break
  }
  return rows.length ? rows : [['']]
}

function withoutCharts(text: string): string {
  return text.replace(/```(?:echarts|omes-blocks)\s*\n[\s\S]*?```/g, '').trim()
}

export function plainAnswer(text: string): string {
  return withoutCharts(text)
    .replace(/\r\n/g, '\n')
    .replace(/\[([^\]]+)]\([^)]*\)/g, '$1')
    .replace(/[*_`]/g, '')
    .trim()
}

export function pictureSource(text: string): { prose: string; options: Record<string, unknown>[] } {
  const lines: string[] = []
  const prose = plainAnswer(text)
  if (prose) lines.push(prose)
  for (const block of messageBlocks(text)) {
    if (block.type === 'metric') {
      for (const item of block.items || []) {
        if (!item || typeof item !== 'object') continue
        lines.push(`${item.label ?? ''} ${item.value ?? ''}`.trim())
      }
    } else if (block.type === 'table') {
      if (block.columns?.length) lines.push(block.columns.join('\t'))
      for (const row of block.rows || []) lines.push(row.map((cell) => String(cell ?? '')).join('\t'))
    }
  }
  return { prose: lines.join('\n').trim(), options: echartsOptions(text) }
}

export function layoutLines(text: string, maxWidth: number, measure: (value: string) => number): string[] {
  const lines: string[] = []
  for (const paragraph of text.split('\n')) {
    if (!paragraph) {
      lines.push('')
      continue
    }
    let current = ''
    for (const char of paragraph) {
      const next = current + char
      if (current && measure(next) > maxWidth) {
        lines.push(current)
        current = char.trim() ? char : ''
      } else {
        current = next
      }
    }
    if (current) lines.push(current)
  }
  return lines
}

export function xlsxBytes(rows: string[][]): Uint8Array {
  const body = rows.map((row, rowIndex) => {
    const cells = row.map((value, colIndex) => {
      const text = xml(value)
      return `<c r="${columnName(colIndex)}${rowIndex + 1}" t="inlineStr"><is><t xml:space="preserve">${text}</t></is></c>`
    }).join('')
    return `<row r="${rowIndex + 1}">${cells}</row>`
  }).join('')
  const sheet = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>${body}</sheetData></worksheet>`
  return zipStore([
    { name: '[Content_Types].xml', data: text(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>`) },
    { name: '_rels/.rels', data: text(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>`) },
    { name: 'xl/workbook.xml', data: text(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="AI" sheetId="1" r:id="rId1"/></sheets></workbook>`) },
    { name: 'xl/_rels/workbook.xml.rels', data: text(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>`) },
    { name: 'xl/worksheets/sheet1.xml', data: text(sheet) },
  ])
}

export function pdfFromJpegs(pages: { width: number; height: number; jpeg: Uint8Array }[]): Uint8Array {
  const chunks: Uint8Array[] = []
  let cursor = 0
  const offsets = [0]
  const push = (bytes: Uint8Array) => {
    chunks.push(bytes)
    cursor += bytes.length
  }
  const add = (id: number, body: Uint8Array) => {
    offsets[id] = cursor
    push(text(`${id} 0 obj\n`))
    push(body)
    push(text('\nendobj\n'))
  }
  push(text('%PDF-1.4\n'))
  const kids: string[] = []
  pages.forEach((_, index) => kids.push(`${3 + index * 3} 0 R`))
  add(1, text('<< /Type /Catalog /Pages 2 0 R >>'))
  add(2, text(`<< /Type /Pages /Count ${pages.length} /Kids [${kids.join(' ')}] >>`))
  pages.forEach((page, index) => {
    const pageId = 3 + index * 3
    const content = text(`q\n595 0 0 842 0 0 cm\n/Im${index} Do\nQ\n`)
    add(pageId, text(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents ${pageId + 1} 0 R /Resources << /XObject << /Im${index} ${pageId + 2} 0 R >> >> >>`))
    add(pageId + 1, concat([text(`<< /Length ${content.length} >>\nstream\n`), content, text('\nendstream')]))
    add(pageId + 2, concat([
      text(`<< /Type /XObject /Subtype /Image /Width ${page.width} /Height ${page.height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${page.jpeg.length} >>\nstream\n`),
      page.jpeg,
      text('\nendstream'),
    ]))
  })
  const xref = cursor
  let table = `xref\n0 ${offsets.length}\n0000000000 65535 f \n`
  for (let id = 1; id < offsets.length; id += 1) table += `${String(offsets[id]).padStart(10, '0')} 00000 n \n`
  push(text(`${table}trailer\n<< /Size ${offsets.length} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF`))
  return concat(chunks)
}

export function renderAnswerPages(text: string): HTMLCanvasElement[] {
  const { prose, options } = pictureSource(text)
  const pages = prose ? textPages(prose.slice(0, 20000)) : []
  for (const option of options) {
    if (pages.length >= PDF_PAGES) break
    pages.push(chartPage(option))
  }
  return pages.length ? pages : textPages(' ')
}

function textPages(source: string): HTMLCanvasElement[] {
  const probe = document.createElement('canvas').getContext('2d')
  if (!probe) return []
  probe.font = FONT
  const maxWidth = PAGE_W - MARGIN * 2
  const lines = layoutLines(source || ' ', maxWidth, (value) => probe.measureText(value).width)
  const perPage = Math.floor((PAGE_H - MARGIN * 2) / LINE)
  const pageCount = Math.min(PDF_PAGES, Math.ceil(lines.length / perPage) || 1)
  const pages: HTMLCanvasElement[] = []
  for (let page = 0; page < pageCount; page += 1) {
    const canvas = document.createElement('canvas')
    canvas.width = PAGE_W
    canvas.height = PAGE_H
    const ctx = canvas.getContext('2d')
    if (!ctx) continue
    ctx.fillStyle = '#ffffff'
    ctx.fillRect(0, 0, PAGE_W, PAGE_H)
    ctx.fillStyle = '#1f1f1f'
    ctx.font = FONT
    ctx.textBaseline = 'top'
    lines.slice(page * perPage, (page + 1) * perPage).forEach((line, index) => {
      ctx.fillText(line, MARGIN, MARGIN + index * LINE)
    })
    pages.push(canvas)
  }
  return pages
}

const PIE_COLORS = ['#1677ff', '#13c2c2', '#52c41a', '#fa8c16', '#eb2f96', '#722ed1']

function chartPage(option: Record<string, unknown>): HTMLCanvasElement {
  const canvas = document.createElement('canvas')
  canvas.width = PAGE_W
  canvas.height = PAGE_H
  const ctx = canvas.getContext('2d')
  if (!ctx) return canvas
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, PAGE_W, PAGE_H)
  ctx.fillStyle = '#1f1f1f'
  ctx.font = FONT
  ctx.textBaseline = 'top'
  ctx.fillText(chartTitle(option), MARGIN, MARGIN)
  const { labels, values, kind } = seriesOf(option)
  const shownLabels = labels.slice(0, 24)
  const shownValues = values.slice(0, 24)
  if (!shownLabels.length) return canvas
  if (kind === 'pie') drawPie(ctx, shownLabels, shownValues)
  else if (kind === 'line') drawLine(ctx, shownLabels, shownValues)
  else drawBars(ctx, shownLabels, shownValues)
  return canvas
}

function chartTitle(option: Record<string, unknown>): string {
  const title = option.title
  if (title && typeof title === 'object' && 'text' in title) return String((title as { text?: unknown }).text || '图表')
  return '图表'
}

function seriesOf(option: Record<string, unknown>): { labels: string[]; values: number[]; kind: string } {
  const series = Array.isArray(option.series) ? option.series[0] as Record<string, unknown> | undefined : undefined
  const kind = String(series?.type || 'bar')
  const raw = series?.data
  if (kind === 'pie' && Array.isArray(raw)) {
    const labels: string[] = []
    const values: number[] = []
    for (const item of raw) {
      if (!item || typeof item !== 'object') continue
      const row = item as { name?: unknown; value?: unknown }
      labels.push(String(row.name ?? ''))
      values.push(Number(row.value) || 0)
    }
    return { labels, values, kind }
  }
  const axis = option.xAxis
  const axisData = axis && typeof axis === 'object' && 'data' in axis ? (axis as { data?: unknown[] }).data : undefined
  const labels = Array.isArray(axisData) ? axisData.map((item) => String(item ?? '')) : []
  const values = Array.isArray(raw) ? raw.map((item) => Number(item) || 0) : []
  return { labels, values, kind }
}

function drawBars(ctx: CanvasRenderingContext2D, labels: string[], values: number[]) {
  const top = MARGIN + 80
  const bottom = PAGE_H - MARGIN - 80
  const left = MARGIN + 20
  const slot = (PAGE_W - left - MARGIN) / labels.length
  const max = Math.max(...values.map((value) => Math.abs(value)), 1)
  labels.forEach((label, index) => {
    const value = values[index] || 0
    const barHeight = (Math.abs(value) / max) * (bottom - top - 40)
    const x = left + index * slot + slot * 0.2
    ctx.fillStyle = '#1677ff'
    ctx.fillRect(x, bottom - barHeight, Math.max(slot * 0.6, 1), barHeight || 1)
    ctx.fillStyle = '#1f1f1f'
    ctx.font = '20px "Microsoft YaHei", "PingFang SC", sans-serif'
    ctx.fillText(label.slice(0, 32), x, bottom + 8)
  })
}

function drawLine(ctx: CanvasRenderingContext2D, labels: string[], values: number[]) {
  const top = MARGIN + 80
  const bottom = PAGE_H - MARGIN - 80
  const left = MARGIN + 20
  const width = PAGE_W - left - MARGIN
  const max = Math.max(...values.map((value) => Math.abs(value)), 1)
  ctx.beginPath()
  ctx.strokeStyle = '#1677ff'
  ctx.lineWidth = 3
  values.forEach((value, index) => {
    const x = left + (labels.length === 1 ? width / 2 : (width * index) / (labels.length - 1))
    const y = bottom - (Math.abs(value) / max) * (bottom - top - 40)
    if (index === 0) ctx.moveTo(x, y)
    else ctx.lineTo(x, y)
  })
  ctx.stroke()
  ctx.fillStyle = '#1f1f1f'
  ctx.font = '20px "Microsoft YaHei", "PingFang SC", sans-serif'
  labels.forEach((label, index) => {
    const x = left + (labels.length === 1 ? width / 2 : (width * index) / (labels.length - 1))
    ctx.fillText(label.slice(0, 32), x, bottom + 8)
  })
}

function drawPie(ctx: CanvasRenderingContext2D, labels: string[], values: number[]) {
  const total = values.reduce((sum, value) => sum + Math.max(value, 0), 0) || 1
  let angle = -Math.PI / 2
  const cx = PAGE_W / 2
  const cy = PAGE_H / 2 - 40
  values.forEach((value, index) => {
    const slice = (Math.max(value, 0) / total) * Math.PI * 2
    ctx.beginPath()
    ctx.moveTo(cx, cy)
    ctx.arc(cx, cy, 360, angle, angle + slice)
    ctx.closePath()
    ctx.fillStyle = PIE_COLORS[index % PIE_COLORS.length]
    ctx.fill()
    angle += slice
  })
  ctx.fillStyle = '#1f1f1f'
  ctx.font = FONT
  labels.slice(0, 8).forEach((label, index) => {
    ctx.fillText(`${label} ${values[index] ?? ''}`, MARGIN, PAGE_H - MARGIN - (Math.min(labels.length, 8) - index) * LINE)
  })
}

export async function pngBlob(pages: HTMLCanvasElement[]): Promise<{ blob: Blob; truncated: boolean }> {
  // shortcut: one PNG stacks five pages; longer answers stay complete in the PDF
  const count = Math.min(pages.length, PNG_PAGES)
  const sheet = document.createElement('canvas')
  sheet.width = PAGE_W
  sheet.height = PAGE_H * count
  const ctx = sheet.getContext('2d')
  if (!ctx) throw new Error('canvas')
  pages.slice(0, count).forEach((page, index) => ctx.drawImage(page, 0, PAGE_H * index))
  const blob = await canvasBlob(sheet, 'image/png')
  return { blob, truncated: pages.length > count }
}

// shortcut: pages are pictures, so Chinese renders; embed a font when the text must be selectable
export async function pdfBlob(pages: HTMLCanvasElement[]): Promise<Blob> {
  const images = await Promise.all(pages.map(async (page) => ({
    width: page.width,
    height: page.height,
    jpeg: await canvasBytes(page, 'image/jpeg', 0.85),
  })))
  return new Blob([toBuffer(pdfFromJpegs(images))], { type: 'application/pdf' })
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

export function exportName(ext: string): string {
  const now = new Date()
  const pad = (value: number) => String(value).padStart(2, '0')
  return `ai-${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}.${ext}`
}

function columnName(index: number): string {
  let n = index + 1
  let name = ''
  while (n > 0) {
    const rem = (n - 1) % 26
    name = String.fromCharCode(65 + rem) + name
    n = Math.floor((n - 1) / 26)
  }
  return name
}

function xml(value: string): string {
  return value
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, '')
    .replace(/[&<>]/g, (char) => (char === '&' ? '&amp;' : char === '<' ? '&lt;' : '&gt;'))
}

function text(value: string): Uint8Array {
  return new TextEncoder().encode(value)
}

function crc32(data: Uint8Array): number {
  let c = 0xffffffff
  for (const byte of data) c = CRC_TABLE[(c ^ byte) & 0xff] ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}

function u16(value: number): Uint8Array {
  const bytes = new Uint8Array(2)
  new DataView(bytes.buffer).setUint16(0, value, true)
  return bytes
}

function u32(value: number): Uint8Array {
  const bytes = new Uint8Array(4)
  new DataView(bytes.buffer).setUint32(0, value, true)
  return bytes
}

function concat(parts: Uint8Array[]): Uint8Array {
  const out = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0))
  let offset = 0
  for (const part of parts) {
    out.set(part, offset)
    offset += part.length
  }
  return out
}

function zipStore(files: { name: string; data: Uint8Array }[]): Uint8Array {
  const now = new Date()
  const time = (now.getHours() << 11) | (now.getMinutes() << 5) | (now.getSeconds() >> 1)
  const day = ((now.getFullYear() - 1980) << 9) | ((now.getMonth() + 1) << 5) | now.getDate()
  const locals: Uint8Array[] = []
  const centrals: Uint8Array[] = []
  let offset = 0
  for (const file of files) {
    const name = text(file.name)
    const crc = crc32(file.data)
    const local = concat([
      u32(0x04034b50), u16(20), u16(0), u16(0), u16(time), u16(day),
      u32(crc), u32(file.data.length), u32(file.data.length),
      u16(name.length), u16(0), name, file.data,
    ])
    centrals.push(concat([
      u32(0x02014b50), u16(20), u16(20), u16(0), u16(0), u16(time), u16(day),
      u32(crc), u32(file.data.length), u32(file.data.length),
      u16(name.length), u16(0), u16(0), u16(0), u16(0), u32(0), u32(offset), name,
    ]))
    offset += local.length
    locals.push(local)
  }
  const central = concat(centrals)
  return concat([
    ...locals,
    central,
    u32(0x06054b50), u16(0), u16(0), u16(files.length), u16(files.length),
    u32(central.length), u32(offset), u16(0),
  ])
}

function canvasBlob(canvas: HTMLCanvasElement, type: string, quality?: number): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error('empty image'))), type, quality)
  })
}

async function canvasBytes(canvas: HTMLCanvasElement, type: string, quality?: number): Promise<Uint8Array> {
  const blob = await canvasBlob(canvas, type, quality)
  return new Uint8Array(await blob.arrayBuffer())
}

function toBuffer(bytes: Uint8Array): ArrayBuffer {
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer
}
