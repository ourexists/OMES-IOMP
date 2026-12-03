<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import * as echarts from 'echarts'
import { chartFileName, echartsOptions } from '@/utils/ai-chart'

const props = defineProps<{ content?: unknown }>()
const { t } = useI18n()
const root = ref<HTMLElement | null>(null)
const options = computed(() => echartsOptions(props.content))
const charts: echarts.ECharts[] = []
let observer: ResizeObserver | null = null

function draw() {
  charts.splice(0).forEach((chart) => chart.dispose())
  observer?.disconnect()
  observer = null
  const host = root.value
  if (!host) return
  host.querySelectorAll<HTMLElement>('.ai-chart__canvas').forEach((box, index) => {
    const option = options.value[index]
    if (!option) return
    const chart = echarts.init(box)
    chart.setOption(option as echarts.EChartsOption)
    charts.push(chart)
  })
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(() => charts.forEach((chart) => chart.resize()))
    observer.observe(host)
  }
}

function save(index: number) {
  const chart = charts[index]
  const option = options.value[index]
  if (!chart || !option) return
  const link = document.createElement('a')
  link.href = chart.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: '#fff' })
  link.download = chartFileName(option)
  link.click()
}

watch(options, () => nextTick(draw), { immediate: true })
onBeforeUnmount(() => {
  observer?.disconnect()
  charts.splice(0).forEach((chart) => chart.dispose())
})
</script>

<template>
  <div v-if="options.length" ref="root" class="ai-chart">
    <div v-for="(option, index) in options" :key="index" class="ai-chart__item">
      <div class="ai-chart__canvas" />
      <button type="button" :aria-label="t('aiPage.downloadImage')" :title="t('aiPage.downloadImage')" @click="save(index)">
        {{ t('aiPage.downloadImage') }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.ai-chart {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 8px;
}

.ai-chart__canvas {
  width: 100%;
  height: 260px;
}

.ai-chart__item button {
  height: 28px;
  margin-top: 4px;
  padding: 0 8px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--omes-color-text-secondary, #595959);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}

.ai-chart__item button:hover {
  background: rgba(0, 0, 0, 0.04);
}
</style>
