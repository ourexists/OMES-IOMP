<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { message } from 'ant-design-vue'
import { useI18n } from 'vue-i18n'
import { useAgent, useCopilotKit } from '@copilotkit/vue/v2'

const props = defineProps<{
  kind: 'regenerate' | 'read'
  label?: string
}>()

const { t } = useI18n()
const { agent } = useAgent()
const { copilotkit } = useCopilotKit()
const root = ref<HTMLButtonElement | null>(null)
const messageId = ref('')
const speaking = ref(false)

onMounted(() => {
  messageId.value = root.value?.closest('[data-message-id]')?.getAttribute('data-message-id') || ''
})

onBeforeUnmount(() => {
  if (speaking.value) window.speechSynthesis?.cancel()
})

const text = computed(() => {
  const current = (agent.value?.messages ?? []).find((item) => item.id === messageId.value)
  return flatten(current?.content)
})

const isLatestAssistant = computed(() => {
  const messages = agent.value?.messages ?? []
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    if (messages[index]?.role === 'assistant') return messages[index]?.id === messageId.value
  }
  return false
})

const shown = computed(() => {
  if (!messageId.value) return false
  if (props.kind === 'regenerate') return isLatestAssistant.value && !agent.value?.isRunning
  return !!text.value && typeof window !== 'undefined' && 'speechSynthesis' in window
})

const aria = computed(() => {
  if (speaking.value) return t('aiPage.stopReading')
  if (props.label) return props.label
  return t(props.kind === 'read' ? 'aiPage.readAloud' : 'aiPage.regenerate')
})

function flatten(content: unknown) {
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

function toggleRead() {
  const synth = window.speechSynthesis
  if (!synth || !text.value) return
  if (speaking.value) {
    synth.cancel()
    speaking.value = false
    return
  }
  synth.cancel()
  const utterance = new SpeechSynthesisUtterance(text.value)
  const lang = document.documentElement.lang || ''
  utterance.lang = lang.toLowerCase().startsWith('en') ? 'en-US' : 'zh-CN'
  utterance.onend = () => {
    speaking.value = false
  }
  utterance.onerror = () => {
    speaking.value = false
  }
  speaking.value = true
  synth.speak(utterance)
}

async function regenerate() {
  const current = agent.value
  if (!current || current.isRunning) return
  const previous = [...current.messages]
  let lastUser = -1
  for (let index = previous.length - 1; index >= 0; index -= 1) {
    if (previous[index]?.role === 'user') {
      lastUser = index
      break
    }
  }
  if (lastUser < 0) return
  current.setMessages(previous.slice(0, lastUser + 1))
  try {
    await copilotkit.value.runAgent({
      agent: current,
      forwardedProps: { regenerate: true },
    })
  } catch {
    current.setMessages(previous)
    message.error(t('aiPage.unavailable'))
  }
}

function onClick() {
  if (props.kind === 'read') toggleRead()
  else void regenerate()
}
</script>

<template>
  <button
    ref="root"
    type="button"
    class="ai-msg-tool"
    :hidden="!shown"
    :aria-label="aria"
    :title="aria"
    @click="onClick"
  >
    <svg v-if="kind === 'regenerate'" viewBox="0 0 24 24" aria-hidden="true">
      <path d="M3 12a9 9 0 0 1 15.5-6.3L21 8" />
      <path d="M21 3v5h-5" />
      <path d="M21 12a9 9 0 0 1-15.5 6.3L3 16" />
      <path d="M3 21v-5h5" />
    </svg>
    <svg v-else viewBox="0 0 24 24" aria-hidden="true">
      <path d="M11 5 6 9H3v6h3l5 4z" />
      <path d="M15.5 8.5a5 5 0 0 1 0 7" />
      <path d="M18 6a8.5 8.5 0 0 1 0 12" />
    </svg>
  </button>
</template>

<style scoped>
.ai-msg-tool {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: rgb(93, 93, 93);
  cursor: pointer;
  -webkit-appearance: none;
  appearance: none;
}

.ai-msg-tool[hidden] {
  display: none;
}

.ai-msg-tool:hover {
  background: #e8e8e8;
}

.ai-msg-tool svg {
  width: 18px;
  height: 18px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}
</style>
