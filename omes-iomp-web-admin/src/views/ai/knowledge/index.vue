<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import dayjs from 'dayjs'
import { CommentOutlined, DatabaseOutlined, DeleteOutlined, UploadOutlined } from '@ant-design/icons-vue'
import { message, Modal } from 'ant-design-vue'
import TableScrollWrap from '@/components/common/TableScrollWrap.vue'
import {
  askAiKnowledge,
  deleteKnowledgeDocument,
  extractAiKnowledge,
  fetchKnowledgeDocuments,
  ingestAiKnowledge,
  type KnowledgeDocument,
  type KnowledgeHit,
} from '@/api/ai'

const { t, te } = useI18n()

const categories = ['fault', 'standard', 'guide', 'asset']

const documents = ref<KnowledgeDocument[]>([])
const provider = ref('')
const keyword = ref('')
const loading = ref(false)

const ingesting = ref(false)
const reading = ref(false)
const fileName = ref('')
const previewOpen = ref(false)
const draftContent = ref('')
const fileInput = ref<HTMLInputElement | null>(null)
const ingestForm = reactive({
  title: '',
  category: 'guide',
  content: '',
})

const asking = ref(false)
const question = ref('')
const topK = ref<number | null>(5)
const answer = ref('')
const hits = ref<KnowledgeHit[]>([])

const filtered = computed(() => {
  const text = keyword.value.trim().toLowerCase()
  if (!text) {
    return documents.value
  }
  return documents.value.filter((item) => {
    const haystack = [item.title, item.preview, label('category', item.category), label('source', item.source)]
      .join(' ')
      .toLowerCase()
    return haystack.includes(text)
  })
})

const columns = computed(() => [
  { title: t('aiPage.colTitle'), key: 'title', dataIndex: 'title', ellipsis: true },
  { title: t('aiPage.colCategory'), key: 'category', width: 108 },
  { title: t('aiPage.colSource'), key: 'source', width: 108 },
  { title: t('aiPage.colChunks'), key: 'chunks', width: 72, align: 'right' as const },
  { title: t('aiPage.colTime'), key: 'time', width: 118 },
  { title: t('aiPage.colAction'), key: 'action', width: 72 },
])

const contentPreview = computed(() => {
  const text = ingestForm.content.trim()
  if (text.length <= 160) {
    return text
  }
  return `${text.slice(0, 160)}…`
})

const providerText = computed(() => {
  if (provider.value.startsWith('postgres')) {
    return t('aiPage.providerPostgres')
  }
  if (provider.value.startsWith('in-memory')) {
    return t('aiPage.providerMemory')
  }
  return provider.value
})

function label(group: 'category' | 'source', value?: string) {
  if (!value) {
    return '-'
  }
  const key = `aiPage.${group}.${value}`
  return te(key) ? t(key) : value
}

function categoryColor(category: string) {
  if (category === 'fault') return 'red'
  if (category === 'standard') return 'blue'
  if (category === 'guide') return 'green'
  if (category === 'inspection') return 'orange'
  return 'default'
}

function formatTime(value?: number) {
  if (!value) {
    return '-'
  }
  const parsed = dayjs(value)
  return parsed.isValid() ? parsed.format('MM-DD HH:mm') : '-'
}

function scoreText(score?: number) {
  if (score == null || score <= 0) {
    return ''
  }
  return `${Math.round(Math.min(score, 1) * 100)}%`
}

function hitPlace(hit: KnowledgeHit) {
  if (hit.pageNo) {
    return t('aiPage.hitPage', { page: hit.pageNo })
  }
  if (hit.paraNo) {
    return t('aiPage.hitPara', { para: hit.paraNo })
  }
  return ''
}

async function load() {
  loading.value = true
  try {
    const result = await fetchKnowledgeDocuments()
    documents.value = result?.documents || []
    provider.value = result?.provider || ''
  } catch {
    // 请求层已提示
  } finally {
    loading.value = false
  }
}

function openPreview() {
  draftContent.value = ingestForm.content
  previewOpen.value = true
}

function applyPreview() {
  const text = draftContent.value.trim()
  if (!text) {
    message.warning(t('aiPage.contentRequired'))
    return
  }
  ingestForm.content = text
  previewOpen.value = false
}

function pickFile() {
  fileInput.value?.click()
}

async function onFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) {
    return
  }
  if (file.size > 8 * 1024 * 1024) {
    message.warning(t('aiPage.fileTooLarge'))
    return
  }
  reading.value = true
  try {
    const result = await extractAiKnowledge(file)
    const text = (result?.text || '').trim()
    if (!text) {
      message.warning(t('aiPage.contentRequired'))
      return
    }
    ingestForm.content = text
    if (!ingestForm.title.trim() && result.title) {
      ingestForm.title = result.title
    }
    fileName.value = file.name
    openPreview()
  } catch {
    // 请求层已提示
  } finally {
    reading.value = false
  }
}

async function onIngest() {
  const title = ingestForm.title.trim()
  const content = ingestForm.content.trim()
  if (!title) {
    message.warning(t('aiPage.docTitleRequired'))
    return
  }
  if (!content) {
    message.warning(t('aiPage.contentRequired'))
    return
  }
  ingesting.value = true
  try {
    const result = await ingestAiKnowledge({
      knowledgeType: 'unstructured',
      category: ingestForm.category,
      sourceName: title,
      textContent: content,
    })
    message.success(t('aiPage.ingested', { count: result.ingested ?? 0 }))
    ingestForm.title = ''
    ingestForm.content = ''
    fileName.value = ''
    previewOpen.value = false
    await load()
  } catch {
    // 请求层已提示
  } finally {
    ingesting.value = false
  }
}

function confirmDelete(row: KnowledgeDocument) {
  Modal.confirm({
    title: t('aiPage.deleteConfirm'),
    content: t('aiPage.deleteConfirmContent', { title: row.title }),
    okText: t('aiPage.confirm'),
    cancelText: t('aiPage.cancel'),
    okType: 'danger',
    onOk: async () => {
      await deleteKnowledgeDocument(row.id)
      message.success(t('aiPage.deleted'))
      await load()
    },
  })
}

async function onAsk() {
  const text = question.value.trim()
  if (!text) {
    message.warning(t('aiPage.questionRequired'))
    return
  }
  asking.value = true
  try {
    const result = await askAiKnowledge(text, topK.value || undefined)
    answer.value = result.answer || ''
    hits.value = result.abstained ? [] : (result.references || [])
  } catch {
    // 请求层已提示
  } finally {
    asking.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="ai-kb">
    <header class="ai-kb__bar">
      <div class="ai-kb__brand">
        <span class="ai-kb__icon ai-kb__icon--primary"><DatabaseOutlined /></span>
        <div>
          <h2>
            {{ t('aiPage.libraryTitle') }}
            <em>{{ t('aiPage.docCount', { count: documents.length }) }}</em>
          </h2>
          <p>
            <span v-if="providerText">{{ providerText }} · </span>{{ t('aiPage.libraryHint') }}
          </p>
        </div>
      </div>
    </header>

    <div class="ai-kb__body">
      <section class="ai-kb__panel ai-kb__list">
        <a-input
          v-model:value="keyword"
          allow-clear
          class="ai-kb__search"
          :placeholder="t('aiPage.searchDoc')"
        />
        <TableScrollWrap :refresh-keys="[filtered.length, keyword]">
          <template #default="{ scrollY, scrollReady }">
            <a-table
              row-key="id"
              size="middle"
              class="scroll-table"
              :class="{ 'scroll-table--pending': !scrollReady }"
              :columns="columns"
              :data-source="filtered"
              :loading="loading"
              :pagination="false"
              :scroll="scrollReady ? { y: scrollY } : undefined"
            >
              <template #bodyCell="{ column, record }">
                <template v-if="column.key === 'title'">
                  <div class="ai-kb__doc-title">{{ record.title }}</div>
                  <div class="ai-kb__doc-meta">
                    {{ t('aiPage.docVersion', { version: record.version || 1 }) }}
                    · {{ record.visibility === 'private' ? t('aiPage.visibilityPrivate') : t('aiPage.visibilityTenant') }}
                  </div>
                  <div v-if="record.preview" class="ai-kb__doc-preview">{{ record.preview }}</div>
                </template>
                <template v-else-if="column.key === 'category'">
                  <a-tag :color="categoryColor(record.category)">{{ label('category', record.category) }}</a-tag>
                </template>
                <template v-else-if="column.key === 'source'">
                  {{ label('source', record.source) }}
                </template>
                <template v-else-if="column.key === 'chunks'">
                  {{ record.chunkCount }}
                </template>
                <template v-else-if="column.key === 'time'">
                  {{ formatTime(record.createdAt) }}
                </template>
                <template v-else-if="column.key === 'action'">
                  <a-button type="text" danger size="small" :title="t('aiPage.delete')" @click="confirmDelete(record)">
                    <template #icon><DeleteOutlined /></template>
                  </a-button>
                </template>
              </template>
              <template #emptyText>
                <a-empty :description="keyword && documents.length ? t('aiPage.noMatch') : t('aiPage.libraryEmpty')" />
              </template>
            </a-table>
          </template>
        </TableScrollWrap>
      </section>

      <div class="ai-kb__rail">
        <section class="ai-kb__panel">
          <header class="ai-kb__head">
            <h3>{{ t('aiPage.addTitle') }}</h3>
          </header>
          <div class="ai-kb__form">
            <label class="ai-kb__field">
              <span>{{ t('aiPage.docTitle') }}</span>
              <a-input v-model:value="ingestForm.title" :placeholder="t('aiPage.docTitle')" />
            </label>
            <label class="ai-kb__field">
              <span>{{ t('aiPage.colCategory') }}</span>
              <a-select v-model:value="ingestForm.category">
                <a-select-option v-for="item in categories" :key="item" :value="item">
                  {{ label('category', item) }}
                </a-select-option>
              </a-select>
            </label>
            <label class="ai-kb__field">
              <span class="ai-kb__field-line">
                <span>{{ t('aiPage.content') }}</span>
                <a-button type="link" size="small" :loading="reading" @click.prevent="pickFile">
                  <template #icon><UploadOutlined /></template>
                  {{ t('aiPage.uploadFile') }}
                </a-button>
              </span>
              <a-textarea
                v-if="!fileName"
                v-model:value="ingestForm.content"
                :rows="5"
                :placeholder="t('aiPage.content')"
              />
              <button v-else type="button" class="ai-kb__preview" @click="openPreview">
                <span class="ai-kb__file">{{ fileName }} · {{ t('aiPage.reviseTitle') }}</span>
                {{ contentPreview }}
              </button>
            </label>
            <input
              ref="fileInput"
              class="ai-kb__file-input"
              type="file"
              accept=".txt,.md,.markdown,.csv,.json,.docx,.pdf,.xlsx,.xlsm,text/plain,application/pdf"
              @change="onFile"
            />
          </div>
          <div class="ai-kb__actions">
            <a-button type="primary" :loading="ingesting" @click="onIngest">{{ t('aiPage.ingest') }}</a-button>
          </div>
        </section>

        <section class="ai-kb__panel ai-kb__test">
          <header class="ai-kb__head">
            <h3>
              <span class="ai-kb__icon ai-kb__icon--cyan"><CommentOutlined /></span>
              {{ t('aiPage.testTitle') }}
            </h3>
          </header>
          <p class="ai-kb__hint">{{ t('aiPage.testHint') }}</p>
          <label class="ai-kb__field">
            <span>{{ t('aiPage.question') }}</span>
            <a-textarea v-model:value="question" :rows="3" :placeholder="t('aiPage.question')" />
          </label>
          <div class="ai-kb__row ai-kb__row--end">
            <label class="ai-kb__field ai-kb__field--inline">
              <span>Top K</span>
              <a-input-number v-model:value="topK" class="ai-kb__topk" :min="1" :max="20" />
            </label>
            <a-button type="primary" :loading="asking" @click="onAsk">{{ t('aiPage.ask') }}</a-button>
          </div>
          <div v-if="hits.length || answer" class="ai-kb__result">
            <h4>{{ t('aiPage.hits') }}</h4>
            <p v-if="!hits.length" class="ai-kb__hint">{{ t('aiPage.noHit') }}</p>
            <article v-for="(hit, index) in hits" :key="`${hit.chunkId || hit.docId || 'hit'}-${index}`" class="ai-kb__hit">
              <header>
                <strong>{{ hit.title || t('aiPage.libraryTitle') }}</strong>
                <span v-if="scoreText(hit.score)">{{ scoreText(hit.score) }}</span>
              </header>
              <p v-if="hitPlace(hit) || hit.chunkId" class="ai-kb__hit-where">
                <span v-if="hitPlace(hit)">{{ hitPlace(hit) }}</span>
                <span v-if="hit.chunkId">{{ t('aiPage.hitChunk', { id: hit.chunkId }) }}</span>
              </p>
              <p>{{ hit.text }}</p>
            </article>
            <h4>{{ t('aiPage.answer') }}</h4>
            <pre class="ai-kb__answer">{{ answer }}</pre>
          </div>
        </section>
      </div>
    </div>
    <a-modal
      v-model:open="previewOpen"
      :title="fileName || t('aiPage.reviseTitle')"
      width="880px"
      :mask-closable="false"
    >
      <p class="ai-kb__hint">{{ t('aiPage.fileLoaded') }}</p>
      <a-textarea v-model:value="draftContent" :rows="18" />
      <template #footer>
        <a-button @click="previewOpen = false">{{ t('aiPage.cancel') }}</a-button>
        <a-button type="primary" @click="applyPreview">{{ t('aiPage.confirm') }}</a-button>
      </template>
    </a-modal>
  </div>
</template>

<style scoped>
.ai-kb {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 16px;
  overflow: auto;
}

.ai-kb__bar,
.ai-kb__panel {
  background: var(--omes-color-bg-muted, #f5f5f5);
  border: 1px solid var(--omes-color-border-secondary, #e0e0e0);
  border-radius: var(--omes-radius-lg, 8px);
}

.ai-kb__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  padding: 14px 16px;
}

.ai-kb__brand {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  min-width: 0;
}

.ai-kb__brand h2 {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--omes-color-text-heading, #242424);
}

.ai-kb__brand em {
  font-style: normal;
  font-size: 13px;
  font-weight: 500;
  color: var(--omes-color-text-tertiary, #616161);
}

.ai-kb__brand p,
.ai-kb__hint {
  margin: 4px 0 0;
  color: var(--omes-color-text-tertiary, #616161);
  font-size: 13px;
  line-height: 1.6;
}

.ai-kb__actions,
.ai-kb__row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.ai-kb__actions,
.ai-kb__row {
  margin-top: 14px;
}

.ai-kb__actions {
  justify-content: flex-end;
}

.ai-kb__row--end {
  align-items: flex-end;
}

.ai-kb__topk {
  width: 88px;
}

.ai-kb__body {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1.45fr) minmax(320px, 0.8fr);
  gap: 16px;
}

.ai-kb__panel {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  padding: 16px;
}

.ai-kb__list {
  overflow: hidden;
}

.ai-kb__search {
  flex-shrink: 0;
  margin-bottom: 12px;
}

.ai-kb__rail {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 0;
  overflow: auto;
}

.ai-kb__test {
  flex: 1;
}

.ai-kb__head h3 {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--omes-color-text-heading, #242424);
}

.ai-kb__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 7px;
  color: var(--omes-color-white, #fff);
  font-size: 14px;
  flex-shrink: 0;
}

.ai-kb__icon--primary {
  background: var(--omes-gradient-primary);
}

.ai-kb__icon--cyan {
  background: var(--omes-gradient-accent-cyan);
}

.ai-kb__form {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-top: 14px;
}

.ai-kb__field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  margin-top: 12px;
  color: var(--omes-color-text-secondary, #424242);
  font-size: 13px;
}

.ai-kb__form .ai-kb__field {
  margin-top: 0;
}

.ai-kb__field-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.ai-kb__field-line .ant-btn {
  height: auto;
  padding: 0;
}

.ai-kb__file-input {
  display: none;
}

.ai-kb__file {
  color: var(--omes-color-text-tertiary, #616161);
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ai-kb__preview {
  display: -webkit-box;
  margin: 0;
  padding: 8px 10px;
  overflow: hidden;
  border: 1px solid var(--omes-color-border-secondary, #e0e0e0);
  border-radius: var(--omes-radius-md, 8px);
  background: var(--omes-color-bg-container, #fff);
  color: var(--omes-color-text, #242424);
  font: inherit;
  font-size: 13px;
  line-height: 1.5;
  text-align: left;
  white-space: pre-wrap;
  cursor: pointer;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 4;
}

.ai-kb__field--inline {
  width: auto;
  margin-top: 0;
}

.ai-kb__doc-title {
  color: var(--omes-color-text-heading, #242424);
  font-weight: 600;
  line-height: 1.4;
}

.ai-kb__doc-meta {
  margin-top: 2px;
  color: var(--omes-color-text-tertiary, #616161);
  font-size: 12px;
  line-height: 1.5;
}

.ai-kb__doc-preview {
  margin-top: 2px;
  color: var(--omes-color-text-tertiary, #616161);
  font-size: 12px;
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ai-kb__result {
  margin-top: 14px;
}

.ai-kb__result h4 {
  margin: 12px 0 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--omes-color-text-heading, #242424);
}

.ai-kb__hit {
  margin-bottom: 8px;
  padding: 10px 12px;
  border-radius: var(--omes-radius-md, 8px);
  background: var(--omes-color-bg-container, #fff);
  border: 1px solid var(--omes-color-border-secondary, #e0e0e0);
}

.ai-kb__hit header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
}

.ai-kb__hit strong {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
}

.ai-kb__hit header span {
  flex-shrink: 0;
  color: var(--omes-color-primary, #0078d4);
  font-size: 12px;
}

.ai-kb__hit-where {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 0 0 6px;
  color: var(--omes-color-text-tertiary, #616161);
  font-size: 12px;
  line-height: 1.4;
}

.ai-kb__hit p,
.ai-kb__answer {
  margin: 0;
  color: var(--omes-color-text, #242424);
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}

.ai-kb__hit p {
  max-height: 7.2em;
  overflow: auto;
}

.ai-kb__answer {
  padding: 12px 14px;
  border-radius: var(--omes-radius-md, 8px);
  background: var(--omes-color-bg-container, #fff);
  border: 1px solid var(--omes-color-border-secondary, #e0e0e0);
  font-family: inherit;
}

@media (max-width: 960px) {
  .ai-kb__body {
    grid-template-columns: 1fr;
  }

  .ai-kb__list {
    min-height: 420px;
  }
}
</style>
