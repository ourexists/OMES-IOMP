import assert from 'node:assert/strict'
import test from 'node:test'
import { chartFileName, echartsOptions } from './ai-chart.ts'
import { layoutLines, pdfFromJpegs, pictureSource, rowsFromAnswer, xlsxBytes } from './ai-export.ts'
import { messageBlocks, splitContextSummary, userMessageView } from './ai-message.ts'

const JPEG = Uint8Array.from([
  0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46, 0x49, 0x46, 0x00, 0x01, 0x01, 0x00, 0x00, 0x01,
  0x00, 0x01, 0x00, 0x00, 0xff, 0xdb, 0x00, 0x43, 0x00, 0x08, 0x06, 0x06, 0x07, 0x06, 0x05, 0x08,
  0x07, 0x07, 0x07, 0x09, 0x09, 0x08, 0x0a, 0x0c, 0x14, 0x0d, 0x0c, 0x0b, 0x0b, 0x0c, 0x19, 0x12,
  0x13, 0x0f, 0x14, 0x1d, 0x1a, 0x1f, 0x1e, 0x1d, 0x1a, 0x1c, 0x1c, 0x20, 0x24, 0x2e, 0x27, 0x20,
  0x22, 0x2c, 0x23, 0x1c, 0x1c, 0x28, 0x37, 0x29, 0x2c, 0x30, 0x31, 0x34, 0x34, 0x34, 0x1f, 0x27,
  0x39, 0x3d, 0x38, 0x32, 0x3c, 0x2e, 0x33, 0x34, 0x32, 0xff, 0xc0, 0x00, 0x0b, 0x08, 0x00, 0x01,
  0x00, 0x01, 0x01, 0x01, 0x11, 0x00, 0xff, 0xc4, 0x00, 0x1f, 0x00, 0x00, 0x01, 0x05, 0x01, 0x01,
  0x01, 0x01, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x02, 0x03, 0x04,
  0x05, 0x06, 0x07, 0x08, 0x09, 0x0a, 0x0b, 0xff, 0xda, 0x00, 0x08, 0x01, 0x01, 0x00, 0x00, 0x3f,
  0x00, 0x7f, 0xff, 0xd9,
])

test('a context summary stays out of the answer', () => {
  const split = splitContextSummary(
    'Here is a summary of the conversation to date:\n\n## SESSION INTENT\n\nChart.\n已为您生成柱状图',
  )
  assert.equal(split.note.includes('SESSION INTENT'), true)
  assert.equal(split.note.includes('Here is a summary'), false)
  assert.equal(split.answer, '已为您生成柱状图')
  assert.deepEqual(splitContextSummary('在线 3 台'), { note: '', answer: '在线 3 台' })
})

test('a sent file stays visible as its name', () => {
  assert.deepEqual(userMessageView([
    { type: 'text', text: '分析下这个表单' },
    { type: 'document', metadata: { filename: '台账.xlsx' }, source: { type: 'data', value: 'YQ==' } },
  ]), { text: '分析下这个表单', files: ['台账.xlsx'] })
  assert.deepEqual(
    userMessageView('分析下这个表单\n\n[文件 台账.xlsx]\n泵\t3'),
    { text: '分析下这个表单', files: ['台账.xlsx'] },
  )
})

test('an echarts fence becomes a chart and stays out of the sheet', () => {
  const text = '如图\n\n```echarts\n{"title":{"text":"在线设备"},"series":[{"type":"bar"}]}\n```'
  const option = echartsOptions(text)[0]
  const series = option.series as { type: string }[]
  assert.equal(series[0].type, 'bar')
  assert.equal(chartFileName(option), '在线设备.png')
  assert.deepEqual(rowsFromAnswer(text), [['如图']])
  const withBlocks = text + '\n\n```omes-blocks\n{"blocks":[{"type":"metric","items":[{"label":"告警条数","value":2}]},{"type":"table","columns":["设备","次数"],"rows":[["EQ-1",2]]}]}\n```'
  assert.equal(messageBlocks(withBlocks)[0].type, 'metric')
  assert.deepEqual(rowsFromAnswer(withBlocks), [['如图']])
  const picture = pictureSource(withBlocks)
  assert.match(picture.prose, /告警条数 2/)
  assert.match(picture.prose, /设备\t次数/)
  assert.match(picture.prose, /EQ-1\t2/)
  assert.equal((picture.options[0].series as { type: string }[])[0].type, 'bar')
  assert.deepEqual(echartsOptions([{ type: 'text', text }]), echartsOptions(text))
})

test('markdown table becomes sheet rows', () => {
  const rows = rowsFromAnswer('| 名称 | 数量 |\n| --- | --- |\n| 泵 | 3 |\n\n共 1 行')
  assert.deepEqual(rows, [['名称', '数量'], ['泵', '3'], ['共 1 行']])
})

test('lines wrap on the measured width', () => {
  assert.deepEqual(layoutLines('abcdef', 3, (value) => value.length), ['abc', 'def'])
})

test('xlsx is a zip Excel can open and pdf wraps the jpeg', () => {
  const bytes = xlsxBytes([['名称', '数量'], ['泵', '3']])
  assert.equal(bytes[0], 0x50)
  assert.equal(bytes[1], 0x4b)
  const sheet = unzip(bytes).get('xl/worksheets/sheet1.xml') || ''
  assert.match(sheet, /名称/)
  assert.match(sheet, /泵/)
  const pdf = new TextDecoder().decode(pdfFromJpegs([{ width: 1, height: 1, jpeg: JPEG }]))
  assert.match(pdf, /^%PDF-1\.4/)
  assert.match(pdf, /DCTDecode/)
  assert.match(pdf, /%%EOF$/)
})

function unzip(bytes: Uint8Array): Map<string, string> {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  const files = new Map<string, string>()
  let offset = 0
  while (offset + 30 <= bytes.length && view.getUint32(offset, true) === 0x04034b50) {
    const compressed = view.getUint32(offset + 18, true)
    const nameLength = view.getUint16(offset + 26, true)
    const extra = view.getUint16(offset + 28, true)
    const start = offset + 30 + nameLength + extra
    const name = new TextDecoder().decode(bytes.subarray(offset + 30, offset + 30 + nameLength))
    files.set(name, new TextDecoder().decode(bytes.subarray(start, start + compressed)))
    offset = start + compressed
  }
  assert.equal(view.getUint32(offset, true), 0x02014b50)
  return files
}
