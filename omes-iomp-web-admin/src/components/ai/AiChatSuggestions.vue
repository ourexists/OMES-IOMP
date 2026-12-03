<script setup lang="ts">
import { reactive, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useConfigureSuggestions } from '@copilotkit/vue/v2'

const { t, locale } = useI18n()
const suggestions = reactive({
  available: 'before-first-message' as const,
  suggestions: [] as { title: string; message: string }[],
})

watch(locale, () => {
  const prompts = [t('aiPage.suggestOnline'), t('aiPage.suggestAlarm'), t('aiPage.suggestInspect')]
  suggestions.suggestions = prompts.map((text) => ({ title: text, message: text }))
}, { immediate: true })

useConfigureSuggestions(suggestions)
</script>

<template>
  <span class="ai-chat-suggestions" hidden />
</template>
