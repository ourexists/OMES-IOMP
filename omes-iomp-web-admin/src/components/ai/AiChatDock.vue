<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { CloseOutlined, CommentOutlined, PlusOutlined } from '@ant-design/icons-vue'
import { useI18n } from 'vue-i18n'
import { CopilotChat, CopilotKitProvider, type CopilotChatLabels } from '@copilotkit/vue/v2'
import '@copilotkit/vue/styles.css'
import { aiRequestHeaders, copilotRuntimeUrl, fetchAiSessions, type AiSession } from '@/api/ai'
import { usePermissionStore } from '@/stores/permission'
import { useAiChatDock } from '@/composables/useAiChatDock'

const { t } = useI18n()
const permissionStore = usePermissionStore()
const { open, alive, toggleAiChat, closeAiChat } = useAiChatDock()

const MIN_W = 480
const MIN_H = 360
const EDGES = ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw'] as const
type Edge = (typeof EDGES)[number]

const allowed = computed(() => permissionStore.canAccessPath('/view/ai_chat'))
const runtimeUrl = copilotRuntimeUrl()
const labels = computed<Partial<CopilotChatLabels>>(() => ({
  chatInputPlaceholder: t('aiPage.placeholder'),
  welcomeMessageText: t('aiPage.hello'),
  chatDisclaimerText: t('aiPage.empty'),
  modalHeaderTitle: t('menu.aiChat'),
}) as Partial<CopilotChatLabels>)
const panelRef = ref<HTMLElement | null>(null)
const pos = ref<{ x: number; y: number } | null>(null)
const size = ref<{ w: number; h: number } | null>(null)
const dragging = ref(false)
const resizing = ref(false)
const sessions = ref<AiSession[]>([])
const threadId = ref<string>()
const chatKey = ref(0)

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
    sessions.value = (await fetchAiSessions()) ?? []
  } catch {
    sessions.value = []
  }
}

function newChat() {
  threadId.value = undefined
  chatKey.value += 1
}

function pickSession(sessionId: string) {
  threadId.value = sessionId
}

watch(open, (value) => {
  if (value) void loadSessions()
}, { immediate: true })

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
  <div v-if="allowed" class="ai-dock">
    <section
      v-if="alive"
      v-show="open"
      ref="panelRef"
      class="ai-dock__panel"
      :class="{ 'is-resizing': resizing }"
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
        <strong class="ai-dock__title">{{ t('menu.aiChat') }}</strong>
        <button type="button" class="ai-dock__close" :aria-label="t('aiPage.close')" @click="closeAiChat">
          <CloseOutlined />
        </button>
      </header>
      <div class="ai-dock__body">
        <aside class="ai-dock__side">
          <button type="button" class="ai-dock__tool" @click="newChat">
            <PlusOutlined />
            {{ t('aiPage.newChat') }}
          </button>
          <ul class="ai-dock__sessions">
            <li v-if="!sessions.length" class="ai-dock__empty">{{ t('aiPage.noSession') }}</li>
            <li v-for="item in sessions" :key="item.sessionId">
              <button
                type="button"
                class="ai-dock__session"
                :class="{ 'is-active': item.sessionId === threadId }"
                @click="pickSession(item.sessionId)"
              >
                {{ item.title || t('aiPage.newChat') }}
              </button>
            </li>
          </ul>
        </aside>
        <div class="ai-dock__chat">
          <CopilotKitProvider
            :runtime-url="runtimeUrl"
            :headers="headers"
            :message-filter="latestUserMessage"
            :enable-inspector="false"
          >
            <CopilotChat
              :key="chatKey"
              agent-id="default"
              :thread-id="threadId"
              :labels="labels"
              @submit-message="loadSessions"
            />
          </CopilotKitProvider>
        </div>
      </div>
    </section>
    <button v-show="!open" type="button" class="ai-dock__launcher" @click="toggleAiChat">
      <CommentOutlined />
      <span>{{ t('menu.aiChat') }}</span>
    </button>
  </div>
</template>

<style scoped>
.ai-dock {
  position: fixed;
  z-index: 40;
  right: 20px;
  bottom: 160px;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
}

.ai-dock__panel {
  position: fixed;
  top: 72px;
  right: 16px;
  display: flex;
  flex-direction: column;
  width: min(960px, calc(100vw - 32px));
  height: min(760px, calc(100vh - 88px));
  min-height: 0;
  overflow: hidden;
  background: var(--omes-color-bg-container);
  border: 1px solid var(--omes-color-border-secondary);
  border-radius: 12px;
  box-shadow: var(--omes-shadow-card), 0 12px 28px rgba(0, 0, 0, 0.12);
}

.ai-dock__head {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 44px;
  padding: 6px 10px 6px 16px;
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
  padding: 10px 8px;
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
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 34px;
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
  margin: 0;
  padding: 0;
  overflow: auto;
  list-style: none;
}

.ai-dock__chat {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.ai-dock__empty {
  padding: 8px;
  color: var(--omes-color-text-quaternary);
  font-size: 13px;
}

.ai-dock__session {
  display: block;
  width: 100%;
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

.ai-dock__session:hover,
.ai-dock__session.is-active {
  background: var(--omes-color-primary-bg);
  color: var(--omes-color-primary);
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
