<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ReloadOutlined, SaveOutlined } from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'
import AdminPanelTitle from '@/components/admin/AdminPanelTitle.vue'
import { fetchAiSystemConfig, saveAiSystemConfig } from '@/api/system-config'
import type { SystemConfigRecord, SystemConfigValue } from '@/types/system-config'

const { t } = useI18n()

const loading = ref(false)
const saving = ref(false)
const form = reactive({
  ollamaBaseUrl: '',
  ollamaChatModel: '',
  ollamaEmbedModel: '',
  portalBaseUrl: '',
  topK: null as number | null,
  scoreMin: null as number | null,
  memoryWindow: null as number | null,
  factHalfLifeDays: null as number | null,
  maxMessageLength: null as number | null,
  maxHistory: null as number | null,
})
let cached: SystemConfigRecord | null = null
const initial = ref('')

const snapshot = computed(() => JSON.stringify(form))
const dirty = computed(() => snapshot.value !== initial.value)

function read(config?: SystemConfigValue) {
  form.ollamaBaseUrl = config?.ollamaBaseUrl || ''
  form.ollamaChatModel = config?.ollamaChatModel || ''
  form.ollamaEmbedModel = config?.ollamaEmbedModel || ''
  form.portalBaseUrl = config?.portalBaseUrl || ''
  form.topK = config?.topK ?? null
  form.scoreMin = config?.scoreMin ?? null
  form.memoryWindow = config?.memoryWindow ?? null
  form.factHalfLifeDays = config?.factHalfLifeDays ?? null
  form.maxMessageLength = config?.maxMessageLength ?? null
  form.maxHistory = config?.maxHistory ?? null
  initial.value = JSON.stringify(form)
}

async function loadConfig() {
  loading.value = true
  try {
    const data = await fetchAiSystemConfig()
    cached = data || null
    read(data?.config)
  } catch {
    cached = null
    read()
  } finally {
    loading.value = false
  }
}

function payloadConfig(): SystemConfigValue {
  return {
    ollamaBaseUrl: form.ollamaBaseUrl.trim(),
    ollamaChatModel: form.ollamaChatModel.trim(),
    ollamaEmbedModel: form.ollamaEmbedModel.trim(),
    portalBaseUrl: form.portalBaseUrl.trim(),
    topK: form.topK,
    scoreMin: form.scoreMin,
    memoryWindow: form.memoryWindow,
    factHalfLifeDays: form.factHalfLifeDays,
    maxMessageLength: form.maxMessageLength,
    maxHistory: form.maxHistory,
  }
}

async function onSave() {
  saving.value = true
  try {
    await saveAiSystemConfig({
      id: cached?.id,
      configKey: 'ai',
      config: payloadConfig(),
    })
    message.success(t('aiSystemConfigPage.savedHint'))
    await loadConfig()
  } catch {
    // 错误已由 request 拦截器提示
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  void loadConfig()
})
</script>

<template>
  <div class="admin-page system-module-page">
    <a-card size="small" class="admin-panel-card">
      <template #title>
        <AdminPanelTitle :subtitle="t('aiSystemConfigPage.subtitle')">
          {{ t('aiSystemConfigPage.title') }}
        </AdminPanelTitle>
      </template>
      <template #extra>
        <a-tag v-if="dirty" color="warning">{{ t('systemConfigPage.unsaved') }}</a-tag>
      </template>
      <a-spin :spinning="loading">
        <a-form layout="vertical" class="ai-config-form">
          <h3>{{ t('aiSystemConfigPage.modelSection') }}</h3>
          <a-form-item :label="t('aiSystemConfigPage.ollamaBaseUrl')">
            <a-input v-model:value="form.ollamaBaseUrl" placeholder="http://127.0.0.1:11434/v1" />
          </a-form-item>
          <a-form-item :label="t('aiSystemConfigPage.ollamaChatModel')">
            <a-input v-model:value="form.ollamaChatModel" placeholder="qwen3.5:4b" />
          </a-form-item>
          <a-form-item :label="t('aiSystemConfigPage.ollamaEmbedModel')">
            <a-input v-model:value="form.ollamaEmbedModel" placeholder="granite-embedding:278m" />
          </a-form-item>
          <a-form-item :label="t('aiSystemConfigPage.portalBaseUrl')">
            <a-input v-model:value="form.portalBaseUrl" placeholder="http://127.0.0.1:10010" />
          </a-form-item>

          <h3>{{ t('aiSystemConfigPage.retrievalSection') }}</h3>
          <div class="ai-config-grid">
            <a-form-item :label="t('aiSystemConfigPage.topK')">
              <a-input-number v-model:value="form.topK" :min="1" :max="50" style="width: 100%" />
            </a-form-item>
            <a-form-item :label="t('aiSystemConfigPage.scoreMin')">
              <a-input-number v-model:value="form.scoreMin" :min="0" :max="1" :step="0.05" style="width: 100%" />
            </a-form-item>
            <a-form-item :label="t('aiSystemConfigPage.memoryWindow')">
              <a-input-number v-model:value="form.memoryWindow" :min="1" :max="50" style="width: 100%" />
            </a-form-item>
            <a-form-item :label="t('aiSystemConfigPage.factHalfLifeDays')">
              <a-input-number v-model:value="form.factHalfLifeDays" :min="0.1" :max="3650" style="width: 100%" />
            </a-form-item>
            <a-form-item :label="t('aiSystemConfigPage.maxMessageLength')">
              <a-input-number v-model:value="form.maxMessageLength" :min="100" :max="20000" style="width: 100%" />
            </a-form-item>
            <a-form-item :label="t('aiSystemConfigPage.maxHistory')">
              <a-input-number v-model:value="form.maxHistory" :min="1" :max="100" style="width: 100%" />
            </a-form-item>
          </div>
          <a-space>
            <a-button type="primary" :loading="saving" :disabled="loading" @click="onSave">
              <template #icon><SaveOutlined /></template>
              {{ t('systemConfigPage.save') }}
            </a-button>
            <a-button :disabled="loading || saving" @click="loadConfig">
              <template #icon><ReloadOutlined /></template>
              {{ t('systemConfigPage.refresh') }}
            </a-button>
          </a-space>
        </a-form>
      </a-spin>
    </a-card>
  </div>
</template>

<style scoped>
.ai-config-form {
  max-width: 720px;
}

.ai-config-form h3 {
  margin: 8px 0 12px;
  font-size: 14px;
}

.ai-config-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0 16px;
}

@media (max-width: 640px) {
  .ai-config-grid {
    grid-template-columns: 1fr;
  }
}
</style>
