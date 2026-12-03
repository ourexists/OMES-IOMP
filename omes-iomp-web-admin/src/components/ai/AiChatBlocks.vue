<script setup lang="ts">
import { computed, ref } from 'vue'
import { message } from 'ant-design-vue'
import { useI18n } from 'vue-i18n'
import request from '@/api/request'
import { downloadBlob } from '@/utils/ai-export'
import { messageBlocks, type AiBlock } from '@/utils/ai-message'

const props = defineProps<{ content?: unknown }>()
const { t } = useI18n()
const busy = ref(false)
const blocks = computed(() =>
  messageBlocks(props.content).filter((block) => block.type !== 'markdown' && block.type !== 'chart'),
)

function steps(block: AiBlock): string[] {
  return (block.items || []).filter((item): item is string => typeof item === 'string')
}

function metrics(block: AiBlock): { label: string; value: string | number }[] {
  return (block.items || []).flatMap((item) => {
    if (!item || typeof item !== 'object') return []
    return [{ label: String(item.label || ''), value: item.value ?? '' }]
  })
}

function sizeText(size?: number) {
  if (!size) return ''
  if (size < 1024) return `${size} B`
  return `${(size / 1024).toFixed(size < 10240 ? 1 : 0)} KB`
}

async function save(block: AiBlock) {
  if (!block.downloadUrl || busy.value) return
  busy.value = true
  try {
    const response = await request.get(block.downloadUrl, { responseType: 'blob' })
    const blob = response.data as Blob
    if (blob.type.includes('json') || blob.type.includes('text')) {
      message.error(t('aiPage.downloadFailed'))
      return
    }
    downloadBlob(blob, block.name || 'download.xlsx')
  } catch {
    // The request interceptor already reports the failure.
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div v-if="blocks.length" class="ai-blocks">
    <template v-for="(block, index) in blocks" :key="index">
      <ul v-if="block.type === 'progress'" class="ai-blocks__progress">
        <li v-for="(item, step) in steps(block)" :key="step">{{ item }}</li>
      </ul>
      <div v-else-if="block.type === 'metric'" class="ai-blocks__metrics">
        <div v-for="(item, metric) in metrics(block)" :key="metric" class="ai-blocks__metric">
          <span>{{ item.label }}</span>
          <strong>{{ item.value }}</strong>
        </div>
      </div>
      <div v-else-if="block.type === 'table'" class="ai-blocks__table">
        <table>
          <thead>
            <tr>
              <th v-for="column in block.columns" :key="column">{{ column }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, rowIndex) in block.rows" :key="rowIndex">
              <td v-for="(cell, cellIndex) in row" :key="cellIndex">{{ cell }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else-if="block.type === 'file'" class="ai-blocks__file">
        <span>{{ block.format }}</span>
        <strong>{{ block.name }}</strong>
        <em>{{ sizeText(block.size) }}</em>
        <button type="button" :disabled="busy" @click="save(block)">{{ t('aiPage.download') }}</button>
      </div>
      <p v-else-if="block.type === 'error'" class="ai-blocks__error">{{ block.content }}</p>
    </template>
  </div>
</template>

<style scoped>
.ai-blocks {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 8px;
}

.ai-blocks__progress {
  margin: 0;
  padding-left: 18px;
  color: var(--omes-color-text-tertiary);
  font-size: 13px;
}

.ai-blocks__metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.ai-blocks__metric {
  min-width: 96px;
  padding: 8px 12px;
  border: 1px solid var(--omes-color-border, #e5e5e5);
  border-radius: 8px;
}

.ai-blocks__metric span {
  display: block;
  color: var(--omes-color-text-tertiary);
  font-size: 12px;
}

.ai-blocks__metric strong {
  font-size: 18px;
  font-weight: 600;
}

.ai-blocks__table {
  overflow: auto;
  max-height: 240px;
  border: 1px solid var(--omes-color-border, #e5e5e5);
  border-radius: 8px;
}

.ai-blocks__table table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.ai-blocks__table th,
.ai-blocks__table td {
  padding: 6px 10px;
  text-align: left;
  border-bottom: 1px solid var(--omes-color-border, #e5e5e5);
}

.ai-blocks__file {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border: 1px solid var(--omes-color-border, #e5e5e5);
  border-radius: 8px;
}

.ai-blocks__file span {
  text-transform: uppercase;
  font-size: 12px;
  color: var(--omes-color-text-tertiary);
}

.ai-blocks__file em {
  color: var(--omes-color-text-tertiary);
  font-style: normal;
  font-size: 12px;
}

.ai-blocks__file button,
.ai-blocks__error {
  margin-left: auto;
}

.ai-blocks__file button {
  height: 28px;
  padding: 0 8px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--omes-color-primary, #1677ff);
  cursor: pointer;
}

.ai-blocks__error {
  margin: 0;
  color: var(--omes-color-error, #cf1322);
}
</style>
