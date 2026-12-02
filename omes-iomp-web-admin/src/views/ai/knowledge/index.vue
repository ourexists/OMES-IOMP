<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { message } from 'ant-design-vue'
import { CommentOutlined, DatabaseOutlined, ReloadOutlined } from '@ant-design/icons-vue'
import { askAiKnowledge, ingestAiKnowledge, reindexAiKnowledge } from '@/api/ai'

const { t } = useI18n()

const reindexLimit = ref<number | null>(null)
const reindexing = ref(false)
const reindexResult = ref('')

const ingesting = ref(false)
const ingestForm = reactive({
  knowledgeType: 'unstructured',
  sourceName: '',
  textContent: '',
  structuredContent: '',
})

const asking = ref(false)
const question = ref('')
const topK = ref<number | null>(5)
const answer = ref('')

async function onReindex() {
  reindexing.value = true
  try {
    const result = await reindexAiKnowledge(reindexLimit.value || undefined)
    reindexResult.value = t('aiPage.indexed', { count: result.indexed ?? 0 })
    message.success(reindexResult.value)
  } catch {
    // 请求层已提示
  } finally {
    reindexing.value = false
  }
}

async function onIngest() {
  const structured = ingestForm.knowledgeType === 'structured'
  const content = structured ? ingestForm.structuredContent.trim() : ingestForm.textContent.trim()
  if (!content) {
    message.warning(t('aiPage.contentRequired'))
    return
  }
  ingesting.value = true
  try {
    const result = await ingestAiKnowledge({
      knowledgeType: ingestForm.knowledgeType,
      sourceName: ingestForm.sourceName.trim() || undefined,
      textContent: structured ? undefined : content,
      structuredContent: structured ? content : undefined,
    })
    message.success(t('aiPage.ingested', { count: result.ingested ?? 0 }))
  } catch {
    // 请求层已提示
  } finally {
    ingesting.value = false
  }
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
  } catch {
    // 请求层已提示
  } finally {
    asking.value = false
  }
}
</script>

<template>
  <div class="ai-kb">
    <section class="ai-kb__panel ai-kb__ingest">
      <header class="ai-kb__head">
        <h3>
          <span class="ai-kb__icon ai-kb__icon--primary"><DatabaseOutlined /></span>
          {{ t('aiPage.ingestTitle') }}
        </h3>
        <a-radio-group v-model:value="ingestForm.knowledgeType" button-style="solid">
          <a-radio-button value="unstructured">{{ t('aiPage.unstructured') }}</a-radio-button>
          <a-radio-button value="structured">{{ t('aiPage.structured') }}</a-radio-button>
        </a-radio-group>
      </header>

      <div class="ai-kb__form">
        <label class="ai-kb__field">
          <span>{{ t('aiPage.sourceName') }}</span>
          <a-input v-model:value="ingestForm.sourceName" :placeholder="t('aiPage.sourceName')" />
        </label>
        <label v-if="ingestForm.knowledgeType === 'unstructured'" class="ai-kb__field ai-kb__field--fill">
          <span>{{ t('aiPage.textContent') }}</span>
          <a-textarea
            v-model:value="ingestForm.textContent"
            :placeholder="t('aiPage.textContent')"
          />
        </label>
        <label v-else class="ai-kb__field ai-kb__field--fill">
          <span>{{ t('aiPage.structuredContent') }}</span>
          <a-textarea
            v-model:value="ingestForm.structuredContent"
            :placeholder="t('aiPage.structuredContent')"
          />
        </label>
      </div>

      <div class="ai-kb__actions">
        <a-button type="primary" :loading="ingesting" @click="onIngest">{{ t('aiPage.ingest') }}</a-button>
      </div>
    </section>

    <div class="ai-kb__rail">
      <section class="ai-kb__panel">
        <header class="ai-kb__head">
          <h3>
            <span class="ai-kb__icon ai-kb__icon--orange"><ReloadOutlined /></span>
            {{ t('aiPage.reindexTitle') }}
          </h3>
        </header>
        <p class="ai-kb__hint">{{ t('aiPage.reindexHint') }}</p>
        <div class="ai-kb__row">
          <a-input-number
            v-model:value="reindexLimit"
            class="ai-kb__limit"
            :min="1"
            :placeholder="t('aiPage.limit')"
          />
          <a-button type="primary" :loading="reindexing" @click="onReindex">{{ t('aiPage.reindex') }}</a-button>
        </div>
        <p v-if="reindexResult" class="ai-kb__result">{{ reindexResult }}</p>
      </section>

      <section class="ai-kb__panel ai-kb__ask">
        <header class="ai-kb__head">
          <h3>
            <span class="ai-kb__icon ai-kb__icon--cyan"><CommentOutlined /></span>
            {{ t('aiPage.askTitle') }}
          </h3>
        </header>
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
        <pre v-if="answer" class="ai-kb__answer">{{ answer }}</pre>
      </section>
    </div>
  </div>
</template>

<style scoped>
.ai-kb {
  height: 100%;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(300px, 0.85fr);
  gap: 16px;
  overflow: auto;
}

.ai-kb__panel {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 16px 18px 18px;
  background: var(--omes-color-bg-muted, #f5f5f5);
  border: 1px solid var(--omes-color-border-secondary, #e0e0e0);
  border-radius: var(--omes-radius-lg, 8px);
}

.ai-kb__ingest,
.ai-kb__rail,
.ai-kb__ask {
  min-height: 0;
}

.ai-kb__rail {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.ai-kb__ask {
  flex: 1;
}

.ai-kb__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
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
}

.ai-kb__icon--primary {
  background: var(--omes-gradient-primary);
}

.ai-kb__icon--orange {
  background: var(--omes-gradient-accent-orange);
}

.ai-kb__icon--cyan {
  background: var(--omes-gradient-accent-cyan);
}

.ai-kb__hint {
  margin: 10px 0 0;
  color: var(--omes-color-text-tertiary, #616161);
  font-size: 13px;
  line-height: 1.6;
}

.ai-kb__form {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 14px;
  margin-top: 16px;
}

.ai-kb__field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  color: var(--omes-color-text-secondary, #424242);
  font-size: 13px;
}

.ai-kb__field--fill {
  flex: 1;
  min-height: 180px;
}

.ai-kb__field--inline {
  width: auto;
}

.ai-kb__field--fill :deep(textarea) {
  flex: 1;
  min-height: 160px;
  resize: none;
}

.ai-kb__actions,
.ai-kb__row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 14px;
}

.ai-kb__actions {
  justify-content: flex-end;
}

.ai-kb__row--end {
  align-items: flex-end;
}

.ai-kb__limit {
  width: 140px;
}

.ai-kb__topk {
  width: 88px;
}

.ai-kb__result {
  margin: 12px 0 0;
  padding: 8px 12px;
  border-radius: var(--omes-radius-md, 8px);
  background: var(--omes-color-primary-bg, #f0f9ff);
  color: var(--omes-color-primary, #0078d4);
  font-size: 13px;
  line-height: 1.5;
}

.ai-kb__answer {
  flex: 1;
  min-height: 96px;
  margin: 14px 0 0;
  padding: 12px 14px;
  overflow: auto;
  border-radius: var(--omes-radius-md, 8px);
  background: var(--omes-color-bg-container, #fff);
  border: 1px solid var(--omes-color-border-secondary, #e0e0e0);
  color: var(--omes-color-text, #242424);
  font-family: inherit;
  font-size: 14px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
}

@media (max-width: 960px) {
  .ai-kb {
    grid-template-columns: 1fr;
  }

  .ai-kb__field--fill {
    min-height: 220px;
  }
}
</style>
