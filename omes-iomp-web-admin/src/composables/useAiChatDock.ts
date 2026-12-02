import { ref } from 'vue'

const open = ref(false)
const alive = ref(false)

export function openAiChat() {
  alive.value = true
  open.value = true
}

export function closeAiChat() {
  open.value = false
}

export function toggleAiChat() {
  if (open.value) {
    closeAiChat()
    return
  }
  openAiChat()
}

export function useAiChatDock() {
  return { open, alive, openAiChat, closeAiChat, toggleAiChat }
}
