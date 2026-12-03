<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { CloseOutlined, CommentOutlined, CustomerServiceOutlined, DeleteOutlined, EditOutlined, InboxOutlined, PlusOutlined, RollbackOutlined } from '@ant-design/icons-vue'
import { message, Modal } from 'ant-design-vue'
import { useI18n } from 'vue-i18n'
import { CopilotKitProvider, type CopilotChatLabels } from '@copilotkit/vue/v2'
import AiChatPane from '@/components/ai/AiChatPane.vue'
import AiChatSuggestions from '@/components/ai/AiChatSuggestions.vue'
import '@copilotkit/vue/styles.css'
import {
  aiRequestHeaders,
  archiveAiSession,
  copilotRuntimeUrl,
  deleteAiSession,
  fetchCopilotThreads,
  renameAiSession,
  unarchiveAiSession,
  type AiSession,
} from '@/api/ai'
import { usePermissionStore } from '@/stores/permission'
import { useAiChatDock } from '@/composables/useAiChatDock'
import ServiceChatWidget from '@/components/im/ServiceChatWidget.vue'

const { t } = useI18n()
const route = useRoute()
const permissionStore = usePermissionStore()
const { open, alive, toggleAiChat, closeAiChat } = useAiChatDock()
const serviceOn = computed(() => route.path !== '/view/im_desk')
const mode = ref<'ai' | 'service'>('ai')

const MIN_W = 480
const MIN_H = 360
const EDGES = ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw'] as const
type Edge = (typeof EDGES)[number]

const allowed = computed(() => permissionStore.canAccessPath('/view/ai_chat'))
const view = computed<'ai' | 'service'>(() => {
  if (!allowed.value) return 'service'
  if (!serviceOn.value) return 'ai'
  return mode.value
})
const runtimeUrl = copilotRuntimeUrl()
const labels = computed<Partial<CopilotChatLabels>>(() => ({
  chatInputPlaceholder: t('aiPage.placeholder'),
  chatInputToolbarAddButtonLabel: t('aiPage.addFile'),
  attachmentRemoveButtonLabel: t('aiPage.removeFile'),
  chatInputToolbarSendButtonLabel: t('aiPage.send'),
  chatInputToolbarStopButtonLabel: t('aiPage.stop'),
  welcomeMessageText: t('aiPage.hello'),
  chatDisclaimerText: t('aiPage.empty'),
  modalHeaderTitle: t('menu.aiChat'),
  reasoningMessageThinkingLabel: t('aiPage.thinking'),
  chatScrollToBottomLabel: t('aiPage.scrollToBottom'),
  assistantMessageToolbarCopyMessageLabel: t('aiPage.copy'),
  assistantMessageToolbarCopyCodeLabel: t('aiPage.copy'),
  assistantMessageToolbarCopyCodeCopiedLabel: t('aiPage.copied'),
  assistantMessageToolbarRegenerateLabel: t('aiPage.regenerate'),
  assistantMessageToolbarReadAloudLabel: t('aiPage.readAloud'),
  userMessageToolbarCopyMessageLabel: t('aiPage.copy'),
}) as Partial<CopilotChatLabels>)
const panelRef = ref<HTMLElement | null>(null)
const pos = ref<{ x: number; y: number } | null>(null)
const size = ref<{ w: number; h: number } | null>(null)
const dragging = ref(false)
const resizing = ref(false)
const sessions = ref<AiSession[]>([])
const panes = ref<string[]>([])
const activeThreadId = ref('')
const runningIds = ref<string[]>([])
const startedIds = ref<string[]>([])
const pendingTitles = ref<Record<string, string>>({})
const showArchived = ref(false)
const editingId = ref<string>()
const draftTitle = ref('')

const visibleSessions = computed(() => {
  if (showArchived.value) return sessions.value
  const known = new Set(sessions.value.map((item) => item.sessionId))
  const pending = panes.value
    .filter((id) => startedIds.value.includes(id) && !known.has(id))
    .map((id) => ({ sessionId: id, title: pendingTitles.value[id] || t('aiPage.newChat') }))
  const listed = sessions.value.map((item) => ({
    ...item,
    title: shownTitle(item.sessionId, item.title),
  }))
  return [...pending, ...listed]
})

const panelStyle = computed(() => {
  const style: Record<string, string> = {}
  if (pos.value) {
    style.left = `${pos.value.x}px`
    style.top = `${pos.value.y}px`
    style.right = 'auto'
    style.bottom = 'auto'
  }
  if (size.value) {
    style.width = `${size.value.w}px`
    style.height = `${size.value.h}px`
  }
  return Object.keys(style).length ? style : undefined
})

let drag: { dx: number; dy: number } | null = null
let grip: { edge: Edge; x: number; y: number; w: number; h: number; left: number; top: number } | null = null

function headers() {
  return aiRequestHeaders()
}

function latestUserMessage<T extends { role?: string }>(messages: T[]): T[] {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const message = messages[index]
    if (message?.role === 'user') {
      return [message]
    }
  }
  return messages.slice(-1)
}

async function loadSessions() {
  try {
    const rows = await fetchCopilotThreads(showArchived.value)
    const listed = new Set(rows.map((item) => item.sessionId))
    sessions.value = rows.filter((item) => (showArchived.value ? item.archived : !item.archived))
    startedIds.value = startedIds.value.filter((id) => !listed.has(id))
    const nextTitles = { ...pendingTitles.value }
    for (const row of rows) {
      if (!isPlaceholderTitle(row.title)) delete nextTitles[row.sessionId]
    }
    pendingTitles.value = nextTitles
  } catch {
    sessions.value = []
  }
}

function ensurePane(threadId: string) {
  if (!panes.value.includes(threadId)) panes.value = [...panes.value, threadId]
  activeThreadId.value = threadId
}

function isBlank(threadId: string) {
  return !saved(threadId) && !startedIds.value.includes(threadId)
}

function newChat() {
  const blank = panes.value.find((id) => isBlank(id))
  if (blank && blank === activeThreadId.value) return
  if (blank) panes.value = panes.value.filter((id) => id !== blank)
  ensurePane(crypto.randomUUID())
}

function isPlaceholderTitle(title?: string) {
  const name = (title || '').trim()
  return !name || name === t('aiPage.newChat') || name === '新对话' || name === 'AI Multi-Agent Session'
}

function titleFromMessage(message: string) {
  const normalized = message.replace(/\s+/g, ' ').trim()
  if (!normalized) return ''
  if (normalized.length <= 24) return normalized
  return `${normalized.slice(0, 24)}...`
}

function shownTitle(sessionId: string, title?: string) {
  const pending = pendingTitles.value[sessionId]
  if (pending && isPlaceholderTitle(title)) return pending
  return title || ''
}

function onSubmit(threadId: string, text: string) {
  const title = titleFromMessage(typeof text === 'string' ? text : '')
  if (title) pendingTitles.value = { ...pendingTitles.value, [threadId]: title }
  if (!startedIds.value.includes(threadId)) startedIds.value = [...startedIds.value, threadId]
  void loadSessions()
}

function pickSession(sessionId: string) {
  ensurePane(sessionId)
}

function setRunning(threadId: string, value: boolean) {
  const has = runningIds.value.includes(threadId)
  if (value && !has) {
    runningIds.value = [...runningIds.value, threadId]
    void loadSessions()
  }
  if (!value && has) {
    runningIds.value = runningIds.value.filter((id) => id !== threadId)
    void loadSessions()
  }
}

function closePane(threadId: string, replace = true) {
  const rest = panes.value.filter((id) => id !== threadId)
  panes.value = rest
  runningIds.value = runningIds.value.filter((id) => id !== threadId)
  startedIds.value = startedIds.value.filter((id) => id !== threadId)
  if (pendingTitles.value[threadId]) {
    const nextTitles = { ...pendingTitles.value }
    delete nextTitles[threadId]
    pendingTitles.value = nextTitles
  }
  if (activeThreadId.value !== threadId) return
  if (rest.length) {
    activeThreadId.value = rest[rest.length - 1]
    return
  }
  activeThreadId.value = ''
  if (replace) newChat()
}

function saved(sessionId: string) {
  return sessions.value.some((item) => item.sessionId === sessionId)
}

newChat()

function confirmDeleteSession(item: AiSession) {
  Modal.confirm({
    title: t('aiPage.deleteSession'),
    content: t('aiPage.deleteSessionContent', { title: item.title || t('aiPage.newChat') }),
    okText: t('aiPage.delete'),
    okType: 'danger',
    cancelText: t('aiPage.cancel'),
    onOk: () => removeSession(item.sessionId),
  })
}

async function removeSession(sessionId: string) {
  if (!saved(sessionId) && !startedIds.value.includes(sessionId)) {
    closePane(sessionId)
    return
  }
  try {
    await deleteAiSession(sessionId)
  } catch {
    message.error(t('aiPage.unavailable'))
    return
  }
  closePane(sessionId)
  message.success(t('aiPage.deleted'))
  await loadSessions()
}

function startRename(item: AiSession) {
  editingId.value = item.sessionId
  draftTitle.value = item.title || ''
}

async function saveRename(item: AiSession) {
  if (editingId.value !== item.sessionId) return
  const name = draftTitle.value.trim()
  editingId.value = undefined
  if (!name || name === (item.title || '').trim()) return
  try {
    await renameAiSession(item.sessionId, name)
  } catch {
    message.error(t('aiPage.unavailable'))
    return
  }
  message.success(t('aiPage.renamed'))
  await loadSessions()
}

function confirmArchive(item: AiSession) {
  Modal.confirm({
    title: t('aiPage.archiveSession'),
    content: t('aiPage.archiveSessionContent', { title: item.title || t('aiPage.newChat') }),
    okText: t('aiPage.archive'),
    cancelText: t('aiPage.cancel'),
    onOk: () => archiveSession(item.sessionId),
  })
}

async function archiveSession(sessionId: string) {
  if (!saved(sessionId) && !startedIds.value.includes(sessionId)) {
    closePane(sessionId)
    return
  }
  try {
    await archiveAiSession(sessionId)
  } catch {
    message.error(t('aiPage.unavailable'))
    return
  }
  closePane(sessionId)
  message.success(t('aiPage.archived'))
  await loadSessions()
}

async function restoreSession(sessionId: string) {
  try {
    await unarchiveAiSession(sessionId)
  } catch {
    message.error(t('aiPage.unavailable'))
    return
  }
  message.success(t('aiPage.restored'))
  await loadSessions()
}

watch(open, (value) => {
  if (!value) return
  pos.value = null
  if (allowed.value) void loadSessions()
}, { immediate: true })

watch(showArchived, () => {
  editingId.value = undefined
  void loadSessions()
})

function clampPos(x: number, y: number, width: number, height: number) {
  const maxX = Math.max(0, window.innerWidth - width)
  const maxY = Math.max(0, window.innerHeight - height)
  return {
    x: Math.min(maxX, Math.max(0, x)),
    y: Math.min(maxY, Math.max(0, y)),
  }
}

function gripCursor(edge: Edge) {
  if (edge === 'n' || edge === 's') return 'ns-resize'
  if (edge === 'e' || edge === 'w') return 'ew-resize'
  if (edge === 'ne' || edge === 'sw') return 'nesw-resize'
  return 'nwse-resize'
}

function onDragStart(event: PointerEvent) {
  if ((event.target as HTMLElement).closest('button') || !panelRef.value) {
    return
  }
  const rect = panelRef.value.getBoundingClientRect()
  drag = { dx: event.clientX - rect.left, dy: event.clientY - rect.top }
  dragging.value = true
  pos.value = { x: rect.left, y: rect.top }
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
  event.preventDefault()
}

function onDragMove(event: PointerEvent) {
  if (!drag || !panelRef.value) {
    return
  }
  const rect = panelRef.value.getBoundingClientRect()
  pos.value = clampPos(event.clientX - drag.dx, event.clientY - drag.dy, rect.width, rect.height)
}

function onDragEnd(event: PointerEvent) {
  if (!drag) {
    return
  }
  drag = null
  dragging.value = false
  const el = event.currentTarget as HTMLElement
  if (el.hasPointerCapture(event.pointerId)) {
    el.releasePointerCapture(event.pointerId)
  }
}

function onGripStart(edge: Edge, event: PointerEvent) {
  if (!panelRef.value) {
    return
  }
  const rect = panelRef.value.getBoundingClientRect()
  grip = { edge, x: event.clientX, y: event.clientY, w: rect.width, h: rect.height, left: rect.left, top: rect.top }
  pos.value = { x: rect.left, y: rect.top }
  size.value = { w: rect.width, h: rect.height }
  resizing.value = true
  document.body.style.cursor = gripCursor(edge)
  document.body.style.userSelect = 'none'
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
  event.preventDefault()
  event.stopPropagation()
}

function onGripMove(event: PointerEvent) {
  if (!grip) {
    return
  }
  const dx = event.clientX - grip.x
  const dy = event.clientY - grip.y
  let left = grip.left
  let top = grip.top
  let w = grip.w
  let h = grip.h
  if (grip.edge.includes('e')) w = grip.w + dx
  if (grip.edge.includes('s')) h = grip.h + dy
  if (grip.edge.includes('w')) {
    w = grip.w - dx
    left = grip.left + dx
  }
  if (grip.edge.includes('n')) {
    h = grip.h - dy
    top = grip.top + dy
  }
  const horizontal = grip.edge.includes('e') || grip.edge.includes('w')
  const vertical = grip.edge.includes('n') || grip.edge.includes('s')
  if (horizontal && w < MIN_W) {
    if (grip.edge.includes('w')) left -= MIN_W - w
    w = MIN_W
  }
  if (vertical && h < MIN_H) {
    if (grip.edge.includes('n')) top -= MIN_H - h
    h = MIN_H
  }
  if (left < 0) {
    w += left
    left = 0
  }
  if (top < 0) {
    h += top
    top = 0
  }
  if (left + w > window.innerWidth) {
    if (grip.edge.includes('w')) left = Math.max(0, window.innerWidth - w)
    else w = window.innerWidth - left
  }
  if (top + h > window.innerHeight) {
    if (grip.edge.includes('n')) top = Math.max(0, window.innerHeight - h)
    else h = window.innerHeight - top
  }
  w = Math.max(0, Math.min(w, window.innerWidth))
  h = Math.max(0, Math.min(h, window.innerHeight))
  pos.value = clampPos(left, top, w, h)
  size.value = { w, h }
}

function clearGrip(event: PointerEvent) {
  if (!grip) {
    return
  }
  grip = null
  resizing.value = false
  document.body.style.cursor = ''
  document.body.style.userSelect = ''
  const el = event.currentTarget as HTMLElement
  if (el.hasPointerCapture(event.pointerId)) {
    el.releasePointerCapture(event.pointerId)
  }
}

function onWindowResize() {
  if (!panelRef.value) {
    return
  }
  const rect = panelRef.value.getBoundingClientRect()
  if (rect.width === 0 || rect.height === 0) {
    return
  }
  let w = size.value?.w ?? rect.width
  let h = size.value?.h ?? rect.height
  const left = pos.value?.x ?? rect.left
  const top = pos.value?.y ?? rect.top
  if (left + w > window.innerWidth) w = Math.max(0, window.innerWidth - Math.max(0, left))
  if (top + h > window.innerHeight) h = Math.max(0, window.innerHeight - Math.max(0, top))
  if (size.value) size.value = { w, h }
  if (pos.value) pos.value = clampPos(left, top, w, h)
}

onMounted(() => window.addEventListener('resize', onWindowResize))
onUnmounted(() => {
  window.removeEventListener('resize', onWindowResize)
  document.body.style.cursor = ''
  document.body.style.userSelect = ''
})
</script>

<template>
  <div v-if="allowed || serviceOn" class="ai-dock">
    <section
      v-if="alive"
      v-show="open"
      ref="panelRef"
      class="ai-dock__panel"
      :class="{ 'is-resizing': resizing, 'is-placed': !!pos }"
      :style="panelStyle"
    >
      <div
        v-for="edge in EDGES"
        :key="edge"
        class="ai-dock__grip"
        :class="`is-${edge}`"
        :aria-label="t('aiPage.resize')"
        @pointerdown="onGripStart(edge, $event)"
        @pointermove="onGripMove"
        @pointerup="clearGrip"
        @pointercancel="clearGrip"
      />
      <header
        class="ai-dock__head"
        :class="{ 'is-dragging': dragging }"
        @pointerdown="onDragStart"
        @pointermove="onDragMove"
        @pointerup="onDragEnd"
        @pointercancel="onDragEnd"
      >
        <div v-if="allowed && serviceOn" class="ai-dock__tabs" @pointerdown.stop>
          <button type="button" class="ai-dock__tab" :class="{ 'is-on': view === 'ai' }" @click="mode = 'ai'">
            <CommentOutlined />
            {{ t('menu.aiChat') }}
          </button>
          <button type="button" class="ai-dock__tab" :class="{ 'is-on': view === 'service' }" @click="mode = 'service'">
            <CustomerServiceOutlined />
            {{ t('imChat.title') }}
          </button>
        </div>
        <strong v-else class="ai-dock__title">{{ view === 'service' ? t('imChat.title') : t('menu.aiChat') }}</strong>
        <button type="button" class="ai-dock__close" :aria-label="t('aiPage.close')" @click="closeAiChat">
          <CloseOutlined />
        </button>
      </header>
      <div class="ai-dock__body">
        <ServiceChatWidget v-if="open && view === 'service'" />
        <aside v-if="allowed" v-show="view === 'ai'" class="ai-dock__side">
          <button type="button" class="ai-dock__tool" @click="newChat">
            <PlusOutlined />
            {{ t('aiPage.newChat') }}
          </button>
          <ul class="ai-dock__sessions">
            <li v-if="!visibleSessions.length" class="ai-dock__empty">
              {{ showArchived ? t('aiPage.noArchived') : t('aiPage.noSession') }}
            </li>
            <li v-for="item in visibleSessions" :key="item.sessionId">
              <div class="ai-dock__row" :class="{ 'is-active': item.sessionId === activeThreadId, 'is-running': runningIds.includes(item.sessionId) }">
                <input
                  v-if="editingId === item.sessionId"
                  v-model="draftTitle"
                  class="ai-dock__rename"
                  :aria-label="t('aiPage.rename')"
                  autofocus
                  @click.stop
                  @keydown.enter.prevent="saveRename(item)"
                  @keydown.esc.prevent="editingId = undefined"
                  @blur="saveRename(item)"
                />
                <button
                  v-else
                  type="button"
                  class="ai-dock__session"
                  :title="item.title || t('aiPage.newChat')"
                  @click="pickSession(item.sessionId)"
                >
                  <i v-if="runningIds.includes(item.sessionId)" class="ai-dock__live" :title="t('aiPage.thinking')" />
                  {{ item.title || t('aiPage.newChat') }}
                </button>
                <div v-if="editingId !== item.sessionId" class="ai-dock__actions">
                  <button
                    type="button"
                    class="ai-dock__icon"
                    :aria-label="t('aiPage.rename')"
                    :title="t('aiPage.rename')"
                    @click="startRename(item)"
                  >
                    <EditOutlined />
                  </button>
                  <button
                    v-if="showArchived"
                    type="button"
                    class="ai-dock__icon"
                    :aria-label="t('aiPage.unarchive')"
                    :title="t('aiPage.unarchive')"
                    @click="restoreSession(item.sessionId)"
                  >
                    <RollbackOutlined />
                  </button>
                  <button
                    v-else
                    type="button"
                    class="ai-dock__icon"
                    :aria-label="t('aiPage.archive')"
                    :title="t('aiPage.archive')"
                    @click="confirmArchive(item)"
                  >
                    <InboxOutlined />
                  </button>
                  <button
                    type="button"
                    class="ai-dock__icon is-danger"
                    :aria-label="t('aiPage.delete')"
                    :title="t('aiPage.delete')"
                    @click="confirmDeleteSession(item)"
                  >
                    <DeleteOutlined />
                  </button>
                </div>
              </div>
            </li>
          </ul>
          <button type="button" class="ai-dock__foot" @click="showArchived = !showArchived">
            {{ showArchived ? t('aiPage.activeSessions') : t('aiPage.archivedSessions') }}
          </button>
        </aside>
        <div v-if="allowed" v-show="view === 'ai'" class="ai-dock__chat">
          <CopilotKitProvider
            :runtime-url="runtimeUrl"
            :headers="headers"
            :message-filter="latestUserMessage"
            :enable-inspector="false"
          >
            <AiChatSuggestions />
            <div class="ai-dock__panes">
              <AiChatPane
                v-for="paneId in panes"
                :key="paneId"
                class="ai-dock__pane"
                :class="{ 'is-hidden': paneId !== activeThreadId }"
                :thread-id="paneId"
                :labels="labels"
                @running="setRunning(paneId, $event)"
                @submit-message="onSubmit(paneId, $event)"
              />
            </div>
          </CopilotKitProvider>
        </div>
      </div>
    </section>
    <button v-show="!open" type="button" class="ai-dock__launcher" @click="toggleAiChat">
      <CustomerServiceOutlined v-if="!allowed" />
      <CommentOutlined v-else />
      <span>{{ allowed ? t('menu.aiChat') : t('imChat.title') }}</span>
    </button>
  </div>
</template>

<style scoped>
.ai-dock {
  position: fixed;
  z-index: 40;
  right: 20px;
  bottom: 108px;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
}

.ai-dock__panel {
  position: fixed;
  top: 50%;
  left: 50%;
  right: auto;
  transform: translate(-50%, -50%);
  display: flex;
  flex-direction: column;
  width: min(960px, calc(100vw - 32px));
  height: min(760px, calc(100vh - 32px));
  min-height: 0;
  overflow: hidden;
  background: var(--omes-color-bg-container);
  border: 1px solid var(--omes-color-border-secondary);
  border-radius: 12px;
  box-shadow: var(--omes-shadow-card), 0 12px 28px rgba(0, 0, 0, 0.12);
}

.ai-dock__panel.is-placed {
  transform: none;
}

.ai-dock__head {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 52px;
  padding: 8px 12px 8px 14px;
  border-bottom: 1px solid var(--omes-color-border-secondary);
  background: var(--omes-gradient-card-head);
  cursor: grab;
  touch-action: none;
  user-select: none;
}

.ai-dock__head.is-dragging {
  cursor: grabbing;
}

.ai-dock__panel.is-resizing,
.ai-dock__panel.is-resizing * {
  cursor: inherit !important;
}

.ai-dock__grip {
  position: absolute;
  z-index: 2;
  touch-action: none;
}

.ai-dock__grip.is-n,
.ai-dock__grip.is-s {
  left: 12px;
  right: 12px;
  height: 6px;
  cursor: ns-resize;
}

.ai-dock__grip.is-n { top: 0; }
.ai-dock__grip.is-s { bottom: 0; }

.ai-dock__grip.is-e,
.ai-dock__grip.is-w {
  top: 12px;
  bottom: 12px;
  width: 6px;
  cursor: ew-resize;
}

.ai-dock__grip.is-e { right: 0; }
.ai-dock__grip.is-w { left: 0; }

.ai-dock__grip.is-nw,
.ai-dock__grip.is-ne,
.ai-dock__grip.is-sw,
.ai-dock__grip.is-se {
  width: 12px;
  height: 12px;
}

.ai-dock__grip.is-nw { top: 0; left: 0; cursor: nwse-resize; }
.ai-dock__grip.is-se { right: 0; bottom: 0; cursor: nwse-resize; }
.ai-dock__grip.is-ne { top: 0; right: 0; cursor: nesw-resize; }
.ai-dock__grip.is-sw { left: 0; bottom: 0; cursor: nesw-resize; }

.ai-dock__tabs {
  display: inline-flex;
  gap: 2px;
  margin-right: auto;
  padding: 3px;
  border-radius: 8px;
  background: var(--omes-color-bg-muted);
}

.ai-dock__tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 12px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--omes-color-text-secondary);
  font: inherit;
  font-size: 13px;
  font-weight: var(--omes-font-weight-semibold);
  line-height: 1;
  cursor: pointer;
}

.ai-dock__tab:hover {
  color: var(--omes-color-text);
}

.ai-dock__tab.is-on {
  background: var(--omes-color-bg-container);
  color: var(--omes-color-primary);
  box-shadow: var(--omes-shadow-card-sm);
}

.ai-dock__title {
  flex: 1;
  min-width: 0;
  font-size: 15px;
  font-weight: var(--omes-font-weight-semibold);
  color: var(--omes-color-text-heading);
}

.ai-dock__close {
  position: relative;
  z-index: 3;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: 0;
  border-radius: var(--omes-radius-sm);
  background: transparent;
  color: var(--omes-color-text-tertiary);
  cursor: pointer;
}

.ai-dock__close:hover {
  background: var(--omes-color-bg-muted);
  color: var(--omes-color-text);
}

.ai-dock__body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: row;
}

.ai-dock__side {
  display: flex;
  flex-direction: column;
  flex: none;
  width: 220px;
  min-height: 0;
  padding: 12px 10px 10px;
  border-right: 1px solid var(--omes-color-border-secondary);
  background: var(--omes-color-bg-layout);
}

.ai-dock__tool,
.ai-dock__session {
  border: 0;
  background: transparent;
  cursor: pointer;
  font: inherit;
}

.ai-dock__tool {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  height: 36px;
  margin-bottom: 8px;
  padding: 0 10px;
  border: 1px solid var(--omes-color-border-secondary);
  border-radius: 8px;
  background: var(--omes-color-bg-container);
  color: var(--omes-color-text);
  font-size: 13px;
  line-height: 1;
}

.ai-dock__tool:hover {
  border-color: var(--omes-color-primary);
  color: var(--omes-color-primary);
}

.ai-dock__sessions {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  margin: 0;
  padding: 0;
  overflow: auto;
  list-style: none;
}

.ai-dock__sessions > li {
  flex: none;
}

.ai-dock__chat,
.ai-dock__panes,
.ai-dock__pane {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.ai-dock__pane.is-hidden {
  display: none;
}

.ai-dock__live {
  display: inline-block;
  width: 6px;
  height: 6px;
  margin-right: 6px;
  border-radius: 50%;
  background: var(--omes-color-primary);
  vertical-align: 1px;
}

.ai-dock__empty {
  margin: auto 0;
  padding: 16px 8px;
  color: var(--omes-color-text-quaternary);
  font-size: 12px;
  line-height: 18px;
  text-align: center;
}

.ai-dock__row {
  position: relative;
  display: flex;
  align-items: center;
  min-height: 34px;
  border-radius: 8px;
}

.ai-dock__row:hover,
.ai-dock__row.is-active {
  background: var(--omes-color-primary-bg);
}

.ai-dock__session {
  display: block;
  flex: 1;
  min-width: 0;
  width: auto;
  padding: 8px;
  border-radius: 6px;
  color: var(--omes-color-text);
  font-size: 13px;
  line-height: 18px;
  text-align: left;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ai-dock__row:hover .ai-dock__session,
.ai-dock__row.is-active .ai-dock__session {
  color: var(--omes-color-primary);
}

.ai-dock__rename {
  flex: 1;
  min-width: 0;
  height: 28px;
  margin: 3px 4px;
  padding: 0 8px;
  border: 1px solid var(--omes-color-primary);
  border-radius: 6px;
  background: var(--omes-color-bg-container);
  color: var(--omes-color-text);
  font: inherit;
  font-size: 13px;
}

.ai-dock__actions {
  position: absolute;
  top: 0;
  right: 0;
  bottom: 0;
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 0 4px 0 16px;
  border-radius: 0 8px 8px 0;
  background: linear-gradient(90deg, transparent, var(--omes-color-bg-layout) 14px);
  opacity: 0;
  pointer-events: none;
}

.ai-dock__row:hover .ai-dock__actions,
.ai-dock__actions:focus-within {
  opacity: 1;
  pointer-events: auto;
  background: linear-gradient(90deg, transparent, var(--omes-color-primary-bg) 14px);
}

.ai-dock__icon {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--omes-color-text-tertiary);
  font-size: 13px;
  cursor: pointer;
  -webkit-appearance: none;
  appearance: none;
}

.ai-dock__icon:hover {
  color: var(--omes-color-primary);
  background: var(--omes-color-bg-container);
}

.ai-dock__icon.is-danger:hover {
  color: var(--omes-color-error, #cf1322);
}

.ai-dock__foot {
  flex: none;
  display: flex;
  align-items: center;
  height: 32px;
  margin-top: 8px;
  padding: 0 10px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--omes-color-text-tertiary);
  font: inherit;
  font-size: 12px;
  text-align: left;
  cursor: pointer;
  -webkit-appearance: none;
  appearance: none;
}

.ai-dock__foot:hover {
  color: var(--omes-color-primary);
  background: var(--omes-color-primary-bg);
}

.ai-dock__chat :deep(.copilotKitChat) {
  flex: 1;
  min-height: 0;
  height: 100%;
}

.ai-dock__chat :deep([data-testid='copilot-chat-input-add']),
.ai-dock__chat :deep([data-testid='copilot-chat-input-start-transcribe']) {
  display: none !important;
}

/* Ant Design reset sets unlayered `button { color: inherit }`, which beats
   CopilotKit's layered text color. The arrow/stop glyph then matches the
   black button and disappears. */
.ai-dock__chat :deep([data-testid='copilot-chat-input-send']) {
  -webkit-appearance: none;
  appearance: none;
  color: #fff;
}

.ai-dock__chat :deep([data-testid='copilot-chat-input-send']:disabled) {
  color: rgb(13, 13, 13);
}

.ai-dock__chat :deep([data-testid='copilot-chat-input-send'] svg) {
  width: 18px;
  height: 18px;
  flex: none;
  stroke: currentColor;
}

.ai-dock__chat :deep([data-testid='copilot-chat-input-send'] svg.cpk\:fill-current) {
  fill: currentColor;
}

.ai-dock__launcher {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 40px;
  padding: 0 16px 0 14px;
  border: 0;
  border-radius: 20px;
  background: var(--omes-gradient-primary);
  color: var(--omes-color-white);
  font-size: 14px;
  font-weight: var(--omes-font-weight-semibold);
  line-height: 1;
  cursor: pointer;
  box-shadow: var(--omes-shadow-primary-icon), 0 8px 18px rgba(0, 120, 212, 0.28);
}

.ai-dock__launcher:hover {
  background: var(--omes-color-primary-hover);
}

.ai-dock__launcher:active {
  background: var(--omes-color-primary-active);
}
</style>
