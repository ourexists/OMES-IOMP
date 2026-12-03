<script setup lang="ts">
import { computed, watch } from 'vue'
import { RightOutlined } from '@ant-design/icons-vue'
import { useI18n } from 'vue-i18n'
import { CopilotChat, CopilotChatReasoningMessage, useAgent, type CopilotChatLabels } from '@copilotkit/vue/v2'
import AiChatMessageActions from '@/components/ai/AiChatMessageActions.vue'

const props = defineProps<{
  threadId: string
  labels: Partial<CopilotChatLabels>
}>()

const emit = defineEmits<{
  running: [value: boolean]
  submitMessage: []
}>()

const { t } = useI18n()
// One proxy per open chat. CopilotChat's shared "default" agent would stop the other thread on switch.
const localAgentId = `pane-${props.threadId}`
const { agent } = useAgent({
  agentId: localAgentId,
  runtimeAgentId: 'default',
  threadId: props.threadId,
})

watch(
  () => agent.value?.isRunning ?? false,
  (value) => emit('running', value),
  { immediate: true },
)

const chatLabels = computed(() => props.labels)

function showReasoning(slotProps: {
  message?: { id?: string; content?: string }
  messages?: { id?: string }[]
  isRunning?: boolean
}) {
  const content = String(slotProps.message?.content || '').trim()
  if (content) return true
  const last = slotProps.messages?.[slotProps.messages.length - 1]
  return !!slotProps.isRunning && !!slotProps.message?.id && last?.id === slotProps.message.id
}

function reasoningLabel(header: { isStreaming: boolean; hasContent: boolean; elapsedSeconds: number }) {
  const seconds = Math.max(1, Math.round(header.elapsedSeconds || 0))
  if (header.isStreaming && !header.hasContent) return t('aiPage.thinking')
  if (header.isStreaming) return t('aiPage.thinkingFor', { n: seconds })
  return t('aiPage.thoughtFor', { n: seconds })
}
</script>

<template>
  <div class="ai-chat-pane">
  <CopilotChat
    :agent-id="localAgentId"
    :thread-id="threadId"
    :labels="chatLabels"
    @submit-message="emit('submitMessage')"
  >
    <template #regenerate-button="{ label }">
      <AiChatMessageActions kind="regenerate" :label="label" />
    </template>
    <template #read-aloud-button="{ label }">
      <AiChatMessageActions kind="read" :label="label" />
    </template>
    <template #reasoning-message="slotProps">
      <CopilotChatReasoningMessage
        v-if="showReasoning(slotProps)"
        :message="slotProps.message"
        :messages="slotProps.messages"
        :is-running="slotProps.isRunning"
      >
        <template #header="header">
          <button
            type="button"
            class="ai-reasoning__head"
            :class="{ 'is-static': !header.hasContent }"
            @click="header.onClick?.()"
          >
            <span>{{ reasoningLabel(header) }}</span>
            <RightOutlined
              v-if="header.hasContent"
              class="ai-reasoning__chevron"
              :class="{ 'is-open': header.isOpen }"
            />
          </button>
        </template>
      </CopilotChatReasoningMessage>
    </template>
    </CopilotChat>
  </div>
</template>

<style scoped>
.ai-chat-pane {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}

.ai-chat-pane :deep(.copilotKitChat) {
  flex: 1;
  min-height: 0;
  height: 100%;
}

.ai-reasoning__head {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin: 2px 0;
  padding: 2px 0;
  border: 0;
  background: transparent;
  color: var(--omes-color-text-tertiary);
  font: inherit;
  font-size: 13px;
  line-height: 20px;
  cursor: pointer;
  -webkit-appearance: none;
  appearance: none;
}

.ai-reasoning__head.is-static {
  cursor: default;
}

.ai-reasoning__chevron {
  font-size: 10px;
  transition: transform 0.2s ease;
}

.ai-reasoning__chevron.is-open {
  transform: rotate(90deg);
}
</style>
