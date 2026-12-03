<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RightOutlined } from '@ant-design/icons-vue'
import { message } from 'ant-design-vue'
import { useI18n } from 'vue-i18n'
import { CopilotChat, CopilotChatAssistantMessage, CopilotChatReasoningMessage, useAgent, type CopilotChatLabels } from '@copilotkit/vue/v2'
import { splitContextSummary } from '@/utils/ai-message'
import AiChatBlocks from '@/components/ai/AiChatBlocks.vue'
import AiChatChart from '@/components/ai/AiChatChart.vue'
import AiChatDownloads from '@/components/ai/AiChatDownloads.vue'
import AiChatMessageActions from '@/components/ai/AiChatMessageActions.vue'
import AiChatUserMessage from '@/components/ai/AiChatUserMessage.vue'

const props = defineProps<{
  threadId: string
  labels: Partial<CopilotChatLabels>
}>()

const emit = defineEmits<{
  running: [value: boolean]
  submitMessage: [text: string]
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
const attachments = computed(() => ({
  enabled: true,
  accept: '.txt,.md,.markdown,.csv,.json,.docx,.pdf,.xlsx,.xlsm',
  maxSize: 8 * 1024 * 1024,
  onUploadFailed: (error: { reason?: string }) => {
    if (error.reason === 'file-too-large') message.warning(t('aiPage.fileTooLarge'))
    else if (error.reason === 'invalid-type') message.warning(t('aiPage.fileType'))
    else message.warning(t('aiPage.fileFailed'))
  },
}))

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

const openNotes = ref<Record<string, boolean>>({})

function contextParts(message?: { content?: unknown }) {
  return splitContextSummary(typeof message?.content === 'string' ? message.content : '')
}

function answerMessage<T extends { content?: unknown }>(message: T): T {
  const { note, answer } = contextParts(message)
  if (!note) return message
  return { ...message, content: answer }
}

function noteOpen(id?: string) {
  return !!id && !!openNotes.value[id]
}

function toggleNote(id?: string) {
  if (!id) return
  openNotes.value = { ...openNotes.value, [id]: !openNotes.value[id] }
}

function reasoningLabel(header: { isStreaming: boolean; hasContent: boolean; elapsedSeconds: number }) {
  const seconds = Math.round(header.elapsedSeconds || 0)
  if (header.isStreaming && seconds < 1) return t('aiPage.thinking')
  if (header.isStreaming) return t('aiPage.thinkingFor', { n: seconds })
  if (seconds < 1) return t('aiPage.thought')
  return t('aiPage.thoughtFor', { n: seconds })
}
</script>

<template>
  <div class="ai-chat-pane">
  <CopilotChat
    :agent-id="localAgentId"
    :thread-id="threadId"
    :labels="chatLabels"
    :attachments="attachments"
    @submit-message="emit('submitMessage', $event)"
  >
    <template #assistant-message="slotProps">
      <div v-if="contextParts(slotProps.message).note" class="ai-reasoning">
        <button
          type="button"
          class="ai-reasoning__head"
          :aria-expanded="noteOpen(slotProps.message?.id)"
          @click="toggleNote(slotProps.message?.id)"
        >
          <RightOutlined class="ai-reasoning__chevron" :class="{ 'is-open': noteOpen(slotProps.message?.id) }" />
          <span>{{ t('aiPage.thought') }}</span>
        </button>
        <div v-if="noteOpen(slotProps.message?.id)" class="ai-reasoning__body">{{ contextParts(slotProps.message).note }}</div>
      </div>
      <CopilotChatAssistantMessage
        v-if="answerMessage(slotProps.message).content"
        :message="answerMessage(slotProps.message)"
        :messages="slotProps.messages"
        :is-running="slotProps.isRunning"
      >
        <template #regenerate-button="{ label }">
          <AiChatMessageActions kind="regenerate" :label="label" />
        </template>
        <template #read-aloud-button="{ label }">
          <AiChatMessageActions kind="read" :label="label" />
        </template>
        <template #toolbar-items>
          <AiChatDownloads />
        </template>
      </CopilotChatAssistantMessage>
    </template>
    <template #user-message="{ message }">
      <AiChatUserMessage :message="message" />
    </template>
    <template #message-after="slotProps">
      <AiChatChart :content="slotProps.message?.content" />
      <AiChatBlocks :content="slotProps.message?.content" />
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
            :class="{ 'is-static': !header.hasContent, 'is-live': header.isStreaming }"
            :aria-expanded="header.hasContent ? header.isOpen : undefined"
            @click="header.onClick?.()"
          >
            <RightOutlined
              v-if="header.hasContent"
              class="ai-reasoning__chevron"
              :class="{ 'is-open': header.isOpen }"
            />
            <span>{{ reasoningLabel(header) }}</span>
            <i v-if="header.isStreaming && !header.hasContent" class="ai-reasoning__dot" />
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

.ai-chat-pane :deep([data-streamdown="code-block"]:has(pre.language-echarts)),
.ai-chat-pane :deep([data-streamdown="code-block"]:has(pre.language-omes-blocks)) {
  display: none;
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

.ai-reasoning__head.is-live span {
  background-image: linear-gradient(
    90deg,
    var(--omes-color-text-quaternary) 0%,
    var(--omes-color-text) 45%,
    var(--omes-color-text-quaternary) 90%
  );
  background-size: 200% 100%;
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  animation: ai-reasoning-shimmer 1.4s linear infinite;
}

.ai-reasoning__chevron {
  font-size: 10px;
  transition: transform 0.2s ease;
}

.ai-reasoning__chevron.is-open {
  transform: rotate(90deg);
}

.ai-reasoning__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  animation: ai-reasoning-pulse 1.2s ease-in-out infinite;
}

.ai-reasoning__body {
  max-height: 220px;
  margin: 2px 0 8px;
  padding: 0 8px 0 10px;
  overflow: auto;
  border-left: 2px solid var(--omes-color-border-secondary);
  color: var(--omes-color-text-tertiary);
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}

/* The kit's open state is a 1fr grid row. In this flex column that row collapses
   and the answer paints over the thought. Size the trace ourselves. */
.ai-chat-pane :deep(.ai-reasoning__head[aria-expanded='false'] + div) {
  display: none;
}

.ai-chat-pane :deep(.ai-reasoning__head[aria-expanded='true'] + div) {
  display: block;
}

.ai-chat-pane :deep(.ai-reasoning__head[aria-expanded='true'] + div > div) {
  max-height: 220px;
  margin: 2px 0 8px;
  padding: 0 8px 0 10px;
  overflow: auto;
  border-left: 2px solid var(--omes-color-border-secondary);
  color: var(--omes-color-text-tertiary);
  font-size: 13px;
  line-height: 1.6;
  word-break: break-word;
}

.ai-chat-pane :deep(.ai-reasoning__head + div [data-streamdown='h1']),
.ai-chat-pane :deep(.ai-reasoning__head + div [data-streamdown='h2']),
.ai-chat-pane :deep(.ai-reasoning__head + div [data-streamdown='h3']),
.ai-chat-pane :deep(.ai-reasoning__head + div [data-streamdown='h4']),
.ai-chat-pane :deep(.ai-reasoning__head + div [data-streamdown='h5']),
.ai-chat-pane :deep(.ai-reasoning__head + div [data-streamdown='h6']) {
  margin: 8px 0 2px;
  color: inherit;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.5;
}

.ai-chat-pane :deep(.ai-reasoning__head + div [data-streamdown='p']) {
  margin: 0 0 6px;
}

.ai-chat-pane :deep(.ai-reasoning__head + div [data-streamdown='ul']),
.ai-chat-pane :deep(.ai-reasoning__head + div [data-streamdown='ol']) {
  margin: 2px 0 6px;
  padding-left: 1.15em;
}

.ai-chat-pane :deep(.ai-reasoning__head + div [data-streamdown='ul']) {
  list-style: disc;
}

.ai-chat-pane :deep(.ai-reasoning__head + div [data-streamdown='ol']) {
  list-style: decimal;
}

.ai-chat-pane :deep(.ai-reasoning__head + div [data-streamdown='strong']) {
  font-weight: 600;
}

@keyframes ai-reasoning-shimmer {
  from { background-position: 100% 0; }
  to { background-position: -100% 0; }
}

@keyframes ai-reasoning-pulse {
  0%, 100% { opacity: 0.35; }
  50% { opacity: 1; }
}
</style>
