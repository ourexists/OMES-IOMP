<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { userMessageView } from '@/utils/ai-message'

const props = defineProps<{
  message: { id?: string; content?: unknown }
}>()

const { t } = useI18n()
const copied = ref(false)
const view = computed(() => userMessageView(props.message?.content))

async function copy() {
  if (!view.value.text || !navigator.clipboard?.writeText) return
  try {
    await navigator.clipboard.writeText(view.value.text)
    copied.value = true
    window.setTimeout(() => {
      copied.value = false
    }, 1500)
  } catch {
    copied.value = false
  }
}
</script>

<template>
  <div class="ai-user" :data-message-id="message.id">
    <div v-if="view.files.length" class="ai-user__files">
      <span v-for="(name, index) in view.files" :key="`${name}-${index}`" class="ai-user__file" :title="name">
        {{ name }}
      </span>
    </div>
    <div v-if="view.text" class="ai-user__bubble">{{ view.text }}</div>
    <button v-if="view.text" type="button" class="ai-user__copy" :aria-label="t('aiPage.copy')" @click="copy">
      {{ copied ? t('aiPage.copied') : t('aiPage.copy') }}
    </button>
  </div>
</template>

<style scoped>
.ai-user {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 6px;
  padding-top: 24px;
}

.ai-user__files {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 6px;
  max-width: 80%;
}

.ai-user__file {
  max-width: 240px;
  overflow: hidden;
  padding: 6px 10px;
  border: 1px solid var(--omes-color-border-secondary);
  border-radius: 10px;
  background: var(--omes-color-bg-container);
  color: var(--omes-color-text);
  font-size: 13px;
  line-height: 20px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ai-user__bubble {
  max-width: 80%;
  padding: 6px 16px;
  border-radius: 18px;
  background: var(--omes-color-fill-quaternary, #f0f0f0);
  color: var(--omes-color-text);
  line-height: 22px;
  white-space: pre-wrap;
  word-break: break-word;
}

.ai-user__copy {
  height: 28px;
  padding: 0 8px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--omes-color-text-tertiary);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  opacity: 0;
}

.ai-user:hover .ai-user__copy {
  opacity: 1;
}
</style>
