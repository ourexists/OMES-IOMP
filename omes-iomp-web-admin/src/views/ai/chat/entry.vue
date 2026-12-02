<script setup lang="ts">
import { onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { openAiChat } from '@/composables/useAiChatDock'

const router = useRouter()

onMounted(() => {
  openAiChat()
  const back = router.options.history.state.back
  if (typeof back === 'string' && back.startsWith('/') && !back.startsWith('/view/ai_chat')) {
    router.back()
    return
  }
  router.replace('/view/overview')
})
</script>

<template>
  <span />
</template>
