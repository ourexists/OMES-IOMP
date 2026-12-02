<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ArrowUpOutlined, CommentOutlined, DeleteOutlined, PlusOutlined } from '@ant-design/icons-vue'
import { XMarkdown } from '@ant-design-x-vue/x-markdown'
import '@ant-design-x-vue/x-markdown/themes/light.css'
import {
  createAiSession,
  deleteAiSession,
  fetchAiMessages,
  fetchAiSessions,
  streamAiChat,
  type AiMessage,
  type AiSession,
} from '@/api/ai'

const { t } = useI18n()
const sessions = ref<AiSession[]>([])
const messages = ref<AiMessage[]>([])
const activeId = ref('')
const draft = ref('')
const pending = ref('')
const loading = ref(false)
const sending = ref(false)
const creating = ref(false)
const liveThought = ref('')
const liveAnswer = ref('')
const phase = ref<'thinking' | 'tool'>('thinking')
const elapsed = ref(1)
let clock = 0
let startedAt = 0
const listRef = ref<HTMLElement | null>(null)
const composerRef = ref<HTMLTextAreaElement | null>(null)

const thread = computed(() => {
  if (!pending.value) {
    return messages.value
  }
  return [
    ...messages.value,
    { id: 'pending-user', sessionId: activeId.value, role: 'user', content: pending.value },
  ]
})

const blocks = computed(() => {
  const rows: Array<
    | { id: string; kind: 'user' | 'answer'; content: string }
    | { id: string; kind: 'thought'; notes: { id: string; role: string; content: string }[] }
  > = []
  let notes: { id: string; role: string; content: string }[] = []
  const flush = (answer: string) => {
    const chunks: string[] = []
    for (const note of notes) {
      const spoken = readSpoken(note.content)
      chunks.push(...spoken.thoughts)
      if (spoken.answer) {
        chunks.push(spoken.answer)
      }
    }
    const kept = keepThought(chunks, answer)
    const seed = notes[0]?.id || 'thought'
    notes = []
    if (!kept.length) {
      return
    }
    rows.push({
      id: `thought-${seed}`,
      kind: 'thought',
      notes: kept.map((content, index) => ({ id: `${seed}-${index}`, role: 'assistant-thought', content })),
    })
  }
  for (const item of thread.value) {
    if (isUser(item.role)) {
      flush('')
      rows.push({ id: item.id, kind: 'user', content: item.content })
    } else if (isFinal(item.role)) {
      const spoken = readSpoken(item.content)
      for (const bit of spoken.thoughts) {
        notes.push({ id: `${item.id}-think`, role: 'assistant-thought', content: bit })
      }
      flush(spoken.answer)
      if (spoken.answer) {
        rows.push({ id: item.id, kind: 'answer', content: spoken.answer })
      }
    } else if (item.role === 'assistant-thought' && item.content) {
      notes.push({ id: item.id, role: item.role, content: item.content })
    }
  }
  flush('')
  return rows
})

function plain(value: string) {
  return value.replace(/\s+/g, '')
}

function readSpoken(content: string) {
  const thoughts: string[] = []
  const answer = content.replace(/<think>([\s\S]*?)<\/think>/gi, (_all, inner: string) => {
    const text = String(inner).trim()
    if (text) {
      thoughts.push(text)
    }
    return ''
  }).trim()
  return { thoughts, answer }
}

function keepThought(chunks: string[], answer: string) {
  const answerKey = plain(answer)
  const kept: string[] = []
  const keys: string[] = []
  for (const chunk of chunks) {
    const bit = chunk.trim()
    const key = plain(bit)
    if (!key || key === answerKey || keys.includes(key)) {
      continue
    }
    kept.push(bit)
    keys.push(key)
  }
  return kept
}

const centered = computed(() => thread.value.length === 0 && !sending.value)

function isUser(role: string) {
  return role === 'user'
}

function isFinal(role: string) {
  return role === 'assistant-final'
}

async function scrollDown() {
  await nextTick()
  const el = listRef.value
  if (el) {
    el.scrollTop = el.scrollHeight
  }
}

async function loadSessions() {
  sessions.value = (await fetchAiSessions()) || []
  if (activeId.value && !sessions.value.some((item) => item.sessionId === activeId.value)) {
    activeId.value = ''
    messages.value = []
  }
}

async function loadMessages() {
  if (!activeId.value) {
    messages.value = []
    return
  }
  messages.value = (await fetchAiMessages(activeId.value)) || []
  await scrollDown()
}

async function choose(sessionId: string) {
  if (sending.value) {
    return
  }
  activeId.value = sessionId
  pending.value = ''
  await loadMessages()
}

async function onCreate() {
  if (sending.value || creating.value) {
    return
  }
  if (activeId.value && messages.value.length === 0 && !pending.value) {
    draft.value = ''
    await nextTick()
    composerRef.value?.focus()
    return
  }
  creating.value = true
  try {
    const created = await createAiSession()
    activeId.value = created?.sessionId || ''
    messages.value = []
    pending.value = ''
    draft.value = ''
    await loadSessions()
    await nextTick()
    composerRef.value?.focus()
  } catch {
    // 请求层已提示
  } finally {
    creating.value = false
  }
}

async function onDelete(sessionId: string) {
  await deleteAiSession(sessionId)
  if (activeId.value === sessionId) {
    onCreate()
  }
  await loadSessions()
}

async function onSend() {
  const text = draft.value.trim()
  if (!text || sending.value) {
    return
  }
  draft.value = ''
  pending.value = text
  liveThought.value = ''
  liveAnswer.value = ''
  phase.value = 'thinking'
  startedAt = Date.now()
  elapsed.value = 1
  window.clearInterval(clock)
  clock = window.setInterval(() => {
    elapsed.value = Math.max(1, Math.floor((Date.now() - startedAt) / 1000))
  }, 250)
  sending.value = true
  await scrollDown()
  try {
    await streamAiChat(text, activeId.value || undefined, {
      onSession: (sessionId) => {
        if (sessionId) {
          activeId.value = sessionId
        }
      },
      onStatus: (next) => {
        phase.value = next === 'tool' ? 'tool' : 'thinking'
      },
      onThought: (value) => {
        liveThought.value = value
        if (phase.value === 'tool') {
          phase.value = 'thinking'
        }
        void scrollDown()
      },
      onAnswer: (value) => {
        liveAnswer.value = value
        phase.value = 'thinking'
        void scrollDown()
      },
      onFinal: (finalAnswer, thought) => {
        liveAnswer.value = finalAnswer
        liveThought.value = thought
        void scrollDown()
      },
    })
    pending.value = ''
    await loadSessions()
    await loadMessages()
  } catch {
    pending.value = ''
    draft.value = text
  } finally {
    window.clearInterval(clock)
    sending.value = false
  }
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    void onSend()
  }
}

onUnmounted(() => window.clearInterval(clock))

onMounted(async () => {
  loading.value = true
  try {
    await loadSessions()
    if (sessions.value.length > 0) {
      activeId.value = sessions.value[0].sessionId
      await loadMessages()
    }
  } catch {
    // 请求层已提示
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <div class="ai-chat">
    <aside class="ai-chat__side">
      <button type="button" class="ai-chat__new" :disabled="creating || sending" @click="onCreate">
        <PlusOutlined />
        <span>{{ t('aiPage.newChat') }}</span>
      </button>
      <div class="ai-chat__side-label">{{ t('aiPage.sessions') }}</div>
      <div v-if="!loading && sessions.length === 0" class="ai-chat__side-empty">
        <CommentOutlined />
        <p>{{ t('aiPage.noSession') }}</p>
      </div>
      <button
        v-for="item in sessions"
        :key="item.sessionId"
        type="button"
        class="ai-chat__session"
        :class="{ 'is-active': item.sessionId === activeId }"
        @click="choose(item.sessionId)"
      >
        <CommentOutlined />
        <span class="ai-chat__title" :title="item.title || t('aiPage.newChat')">{{ item.title || t('aiPage.newChat') }}</span>
        <DeleteOutlined class="ai-chat__delete" :aria-label="t('aiPage.delete')" @click.stop="onDelete(item.sessionId)" />
      </button>
    </aside>

    <section class="ai-chat__stage" :class="{ 'is-centered': centered }">
      <div v-if="centered" class="ai-chat__hello">
        <div class="ai-chat__mark">AI</div>
        <h1>{{ t('aiPage.hello') }}</h1>
        <p>{{ t('aiPage.empty') }}</p>
      </div>
      <div v-else ref="listRef" class="ai-chat__thread">
        <div class="ai-chat__column">
          <template v-for="item in blocks" :key="item.id">
            <article v-if="item.kind === 'user'" class="ai-chat__turn is-user">
              <div class="ai-chat__text">{{ item.content }}</div>
            </article>
            <details v-else-if="item.kind === 'thought'" class="ai-chat__thought">
              <summary>{{ t('aiPage.thought') }}</summary>
              <div v-for="note in item.notes" :key="note.id" class="ai-chat__note">
                <XMarkdown class-name="x-markdown-light" :content="note.content" open-links-in-new-tab />
              </div>
            </details>
            <article v-else class="ai-chat__turn">
              <div class="ai-chat__who">{{ t('aiPage.assistant') }}</div>
              <XMarkdown class-name="x-markdown-light" :content="item.content" open-links-in-new-tab />
            </article>
          </template>
          <div v-if="sending" class="ai-chat__live">
            <details class="ai-chat__thought" open>
              <summary>
                {{
                  phase === 'tool'
                    ? t('aiPage.lookingUp', { n: elapsed })
                    : liveAnswer
                      ? t('aiPage.thoughtFor', { n: elapsed })
                      : t('aiPage.thinkingFor', { n: elapsed })
                }}
              </summary>
              <div v-if="liveThought" class="ai-chat__note" :class="{ 'is-streaming': !liveAnswer }">
                <XMarkdown class-name="x-markdown-light" :content="liveThought" open-links-in-new-tab />
              </div>
              <div v-else class="ai-chat__thinking">
                <span /><span /><span />
              </div>
            </details>
            <article v-if="liveAnswer" class="ai-chat__turn is-streaming">
              <div class="ai-chat__who">{{ t('aiPage.assistant') }}</div>
              <XMarkdown class-name="x-markdown-light" :content="liveAnswer" open-links-in-new-tab />
            </article>
          </div>
        </div>
      </div>

      <form class="ai-chat__dock" @submit.prevent="onSend">
        <div class="ai-chat__composer">
          <textarea
            ref="composerRef"
            v-model="draft"
            rows="1"
            :maxlength="2000"
            :placeholder="t('aiPage.placeholder')"
            :disabled="sending"
            @keydown="onKeydown"
          />
          <button type="submit" class="ai-chat__send" :disabled="sending || !draft.trim()" :aria-label="t('aiPage.send')">
            <ArrowUpOutlined />
          </button>
        </div>
      </form>
    </section>
  </div>
</template>

<style scoped>
.ai-chat {
  display: flex;
  width: 100%;
  height: 100%;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  background: var(--omes-color-bg-container, #fff);
  color: var(--omes-color-text, #0d0d0d);
}

.ai-chat__side {
  width: 260px;
  flex: none;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 12px 8px;
  background: var(--omes-color-bg-muted, #f7f7f8);
  overflow: auto;
}

.ai-chat__new,
.ai-chat__session {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  border: 0;
  background: transparent;
  color: inherit;
  text-align: left;
  cursor: pointer;
  border-radius: 10px;
}

.ai-chat__new {
  height: 40px;
  padding: 0 12px;
  margin-bottom: 8px;
  font-weight: 600;
}

.ai-chat__new:disabled {
  opacity: 0.6;
  cursor: default;
}

.ai-chat__new:hover:not(:disabled),
.ai-chat__session:hover {
  background: color-mix(in srgb, var(--omes-color-text, #000) 6%, transparent);
}

.ai-chat__session {
  height: 40px;
  padding: 0 6px 0 10px;
  font-size: 14px;
}

.ai-chat__session > :deep(.anticon) {
  flex: none;
}

.ai-chat__title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ai-chat__session.is-active {
  background: color-mix(in srgb, var(--omes-color-text, #000) 8%, transparent);
}

.ai-chat__delete {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 6px;
  opacity: 0;
  color: var(--omes-color-text-secondary, #6b6b6b);
}

.ai-chat__session:hover .ai-chat__delete,
.ai-chat__session:focus-within .ai-chat__delete {
  opacity: 1;
}

.ai-chat__delete:hover {
  background: color-mix(in srgb, var(--omes-color-text, #000) 8%, transparent);
  color: var(--omes-color-error, #b10e1c);
}

.ai-chat__side-label {
  margin: 8px 12px 4px;
  font-size: 12px;
  color: var(--omes-color-text-tertiary, #8e8e8e);
}

.ai-chat__side-empty {
  margin-top: 36px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  color: var(--omes-color-text-tertiary, #8e8e8e);
  font-size: 13px;
}

.ai-chat__side-empty p {
  margin: 0;
}

.ai-chat__stage {
  flex: 1 1 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
  border-left: 1px solid var(--omes-color-border, #ececec);
}

.ai-chat__stage.is-centered {
  justify-content: center;
}

.ai-chat__hello {
  text-align: center;
  margin-bottom: 28px;
}

.ai-chat__mark,
.ai-chat__who {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 22px;
  padding: 0 8px;
  border-radius: 999px;
  background: var(--omes-color-text, #0d0d0d);
  color: var(--omes-color-bg-container, #fff);
  font-size: 12px;
  line-height: 1;
}

.ai-chat__hello h1 {
  margin: 14px 0 8px;
  font-size: 28px;
  font-weight: 500;
}

.ai-chat__hello p {
  margin: 0;
  color: var(--omes-color-text-secondary, #6b6b6b);
  font-size: 14px;
}

.ai-chat__thread {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.ai-chat__column {
  width: min(720px, calc(100% - 48px));
  margin: 0 auto;
  padding: 28px 0 12px;
}

.ai-chat__turn {
  margin: 0 0 22px;
  font-size: 16px;
  line-height: 1.7;
  word-break: break-word;
}

.ai-chat__turn.is-user {
  display: flex;
  justify-content: flex-end;
}

.ai-chat__turn.is-user .ai-chat__text {
  max-width: 80%;
  padding: 10px 16px;
  border-radius: 22px;
  background: var(--omes-color-bg-muted, #f4f4f4);
  white-space: pre-wrap;
}

.ai-chat__turn :deep(.x-markdown),
.ai-chat__note :deep(.x-markdown) {
  white-space: normal;
}

.ai-chat__turn :deep(.x-markdown) > :last-child,
.ai-chat__note :deep(.x-markdown) > :last-child {
  margin-bottom: 0;
}

.ai-chat__who {
  margin-bottom: 8px;
  background: transparent;
  color: var(--omes-color-text-secondary, #6b6b6b);
  padding: 0;
  height: auto;
  justify-content: flex-start;
}

.ai-chat__thought {
  margin: 0 0 10px;
  font-size: 13px;
  line-height: 1.55;
  color: var(--omes-color-text-secondary, #6b6b6b);
}

.ai-chat__thought summary {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  width: fit-content;
  color: var(--omes-color-text-tertiary, #8e8e8e);
  cursor: pointer;
  list-style: none;
  user-select: none;
}

.ai-chat__thought summary::-webkit-details-marker {
  display: none;
}

.ai-chat__thought summary::before {
  content: '';
  width: 0;
  height: 0;
  border-style: solid;
  border-width: 4px 0 4px 5px;
  border-color: transparent transparent transparent currentColor;
  transition: transform 0.15s ease;
}

.ai-chat__thought[open] summary::before {
  transform: rotate(90deg);
}

.ai-chat__note {
  margin-top: 8px;
  padding-left: 12px;
  border-left: 2px solid var(--omes-color-border, #ececec);
  word-break: break-word;
}

.ai-chat__live {
  margin-bottom: 8px;
}

.ai-chat__note.is-streaming :deep(.x-markdown)::after,
.ai-chat__turn.is-streaming :deep(.x-markdown)::after {
  content: '';
  display: inline-block;
  width: 2px;
  height: 1em;
  margin-left: 2px;
  vertical-align: text-bottom;
  background: currentColor;
  animation: ai-chat-caret 1s steps(1) infinite;
}

@keyframes ai-chat-caret {
  50% {
    opacity: 0;
  }
}

.ai-chat__thinking {
  display: flex;
  gap: 5px;
  height: 22px;
  margin-top: 8px;
  align-items: center;
}

.ai-chat__thinking span {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--omes-color-text-tertiary, #8e8e8e);
  animation: ai-chat-pulse 1s infinite ease-in-out;
}

.ai-chat__thinking span:nth-child(2) {
  animation-delay: 0.15s;
}

.ai-chat__thinking span:nth-child(3) {
  animation-delay: 0.3s;
}

@keyframes ai-chat-pulse {
  0%,
  80%,
  100% {
    opacity: 0.25;
  }
  40% {
    opacity: 1;
  }
}

.ai-chat__dock {
  width: min(720px, calc(100% - 48px));
  margin: 0 auto 18px;
}

.ai-chat__stage.is-centered .ai-chat__dock {
  margin-bottom: 0;
}

.ai-chat__composer {
  display: flex;
  align-items: flex-end;
  gap: 8px;
  padding: 8px 8px 8px 16px;
  border: 1px solid var(--omes-color-border, #e5e5e5);
  border-radius: 26px;
  background: var(--omes-color-bg-container, #fff);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.06);
}

.ai-chat__composer textarea {
  flex: 1;
  min-height: 24px;
  max-height: 180px;
  margin: 8px 0;
  padding: 0;
  border: 0;
  resize: none;
  outline: none;
  background: transparent;
  color: inherit;
  font: inherit;
  line-height: 1.5;
  field-sizing: content;
}

.ai-chat__send {
  width: 34px;
  height: 34px;
  flex: none;
  border: 0;
  border-radius: 50%;
  background: var(--omes-color-text, #0d0d0d);
  color: var(--omes-color-bg-container, #fff);
  cursor: pointer;
}

.ai-chat__send:disabled {
  background: color-mix(in srgb, var(--omes-color-text, #000) 18%, transparent);
  color: var(--omes-color-bg-container, #fff);
  cursor: default;
}
</style>
