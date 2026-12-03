<script setup lang="ts">
import { computed, ref } from 'vue'
import { message } from 'ant-design-vue'
import { useI18n } from 'vue-i18n'
import { useAgent } from '@copilotkit/vue/v2'
import { downloadBlob, exportName, pdfBlob, pngBlob, renderAnswerPages, rowsFromAnswer, xlsxBytes } from '@/utils/ai-export'
import { messageBlocks } from '@/utils/ai-message'

const { t } = useI18n()
const { agent } = useAgent()
const root = ref<HTMLElement | null>(null)
const busy = ref(false)
const hasFile = computed(() => {
  const id = root.value?.closest('[data-message-id]')?.getAttribute('data-message-id') || ''
  const current = (agent.value?.messages ?? []).find((item) => item.id === id)
  return messageBlocks(current?.content).some((block) => block.type === 'file')
})

function answer(): string {
  const id = root.value?.closest('[data-message-id]')?.getAttribute('data-message-id') || ''
  const current = (agent.value?.messages ?? []).find((item) => item.id === id)
  const content = current?.content
  if (typeof content === 'string') return content.trim()
  if (!Array.isArray(content)) return ''
  return content
    .map((part) => {
      if (typeof part === 'string') return part
      if (part && typeof part === 'object' && 'text' in part) return String((part as { text?: unknown }).text || '')
      return ''
    })
    .filter((part) => part.trim())
    .join('\n')
    .trim()
}

async function run(kind: 'xlsx' | 'pdf' | 'png') {
  const text = answer()
  if (!text || busy.value) return
  busy.value = true
  try {
    if (kind === 'xlsx') {
      const bytes = xlsxBytes(rowsFromAnswer(text))
      const blob = new Blob([bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer], {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      })
      downloadBlob(blob, exportName('xlsx'))
      return
    }
    const pages = renderAnswerPages(text)
    if (!pages.length) throw new Error('empty')
    if (kind === 'pdf') {
      downloadBlob(await pdfBlob(pages), exportName('pdf'))
      return
    }
    const image = await pngBlob(pages)
    downloadBlob(image.blob, exportName('png'))
    if (image.truncated) message.info(t('aiPage.imageTruncated'))
  } catch {
    message.error(t('aiPage.downloadFailed'))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <span ref="root" class="ai-export">
    <button v-if="!hasFile" type="button" :disabled="busy" :aria-label="t('aiPage.downloadExcel')" :title="t('aiPage.downloadExcel')" @click="run('xlsx')">Excel</button>
    <button type="button" :disabled="busy" :aria-label="t('aiPage.downloadPdf')" :title="t('aiPage.downloadPdf')" @click="run('pdf')">PDF</button>
    <button type="button" :disabled="busy" :aria-label="t('aiPage.downloadImage')" :title="t('aiPage.downloadImage')" @click="run('png')">{{ t('aiPage.image') }}</button>
  </span>
</template>

<style scoped>
.ai-export {
  display: inline-flex;
  align-items: center;
  gap: 2px;
}

.ai-export button {
  height: 32px;
  padding: 0 6px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: rgb(93, 93, 93);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}

.ai-export button:hover:not(:disabled) {
  background: #e8e8e8;
}

.ai-export button:disabled {
  cursor: default;
  opacity: 0.5;
}
</style>
