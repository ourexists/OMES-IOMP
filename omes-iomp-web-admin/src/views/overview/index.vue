<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import dayjs from 'dayjs'
import * as echarts from 'echarts'
import { AlertOutlined, CheckOutlined, DashboardOutlined, ReloadOutlined } from '@ant-design/icons-vue'
import type { WorkshopNode } from '@/api/device'
import {
  fetchAlarmMessagePage,
  fetchEquipOnlineTrend,
  fetchEquipRealtimeCount,
  markAlarmMessageRead,
  type AlarmMessageRecord,
  type EquipCountResult,
} from '@/api/overview'
import { storeToRefs } from 'pinia'
import WorkshopTreeSelect from '@/components/WorkshopTreeSelect.vue'
import { useThemeStore } from '@/stores/theme'
import { Empty, message } from 'ant-design-vue'

const POLL_MS = 10_000
const ALARM_PAGE_SIZE = 5
const ALARM_ROUTE = '/view/notify_tables'

const STATUS = {
  run: '#10b981',
  stop: '#f59e0b',
  offline: '#94a3b8',
  alarm: '#f43f5e',
  online: '#0ea5e9',
  rest: '#cbd5e1',
} as const

type TrendPoint = [string | Date, number]

const { t, locale } = useI18n()
const router = useRouter()
const themeStore = useThemeStore()
const { omesTokens, variant } = storeToRefs(themeStore)

const pageRef = ref<HTMLElement | null>(null)
const countChartRef = ref<HTMLElement | null>(null)
const todayChartRef = ref<HTMLElement | null>(null)
const statusChartRef = ref<HTMLElement | null>(null)
const trendChartRef = ref<HTMLElement | null>(null)

let countChart: echarts.ECharts | null = null
let todayChart: echarts.ECharts | null = null
let statusChart: echarts.ECharts | null = null
let trendChart: echarts.ECharts | null = null
let resizeObserver: ResizeObserver | null = null
let pollTimer: ReturnType<typeof setInterval> | null = null
let clockTimer: ReturnType<typeof setInterval> | null = null
let freshAlarmTimer: ReturnType<typeof setTimeout> | null = null
let alarmLock = false
let alarmKey = ''

const selectedWorkshop = ref<WorkshopNode | null>(null)
const countLoading = ref(false)
const todayLoading = ref(false)
const trendLoading = ref(false)
const alarmLoading = ref(false)
const counts = shallowRef<EquipCountResult>({})
const countLock = ref(false)
const todayLock = ref(false)
const trendLock = ref(false)
const todayData = ref<TrendPoint[]>([])
const weekData = ref<TrendPoint[]>([])
const alarmData = ref<AlarmMessageRecord[]>([])
const alarmTotal = ref(0)
const freshAlarmIds = ref<string[]>([])
const clockDate = ref('')
const clockTime = ref('')

let todayRange: { start: Date; end: Date } | null = null
let weekRange: { start: Date; end: Date } | null = null

const unitLabel = computed(() => t('overviewPage.unitDevice'))

function percent(part: number, total: number) {
  if (total <= 0) {
    return 0
  }
  return Math.round((part * 100) / total)
}

function formatCount(value?: number) {
  return (value ?? 0).toLocaleString()
}

function seriesPeak(data: TrendPoint[]) {
  if (!data.length) {
    return null
  }
  return Math.max(...data.map((item) => item[1]))
}

const rates = computed(() => {
  const total = counts.value.total ?? 0
  const online = percent(counts.value.online ?? 0, total)
  const run = percent(counts.value.run ?? 0, total)
  const normal = percent(Math.max(0, (counts.value.online ?? 0) - (counts.value.alarm ?? 0)), total)
  // shortcut: 综合分是在线率、运行率、正常率的均值，不是标准 OEE；正常率只计在线且未告警
  const score = total > 0 ? Math.round((online + run + normal) / 3) : 0
  return { total, online, run, normal, score }
})

const grade = computed(() => {
  if (!rates.value.total) {
    return { key: 'overviewPage.gradeEmpty', tone: 'empty' }
  }
  const score = rates.value.score
  if (score >= 90) {
    return { key: 'overviewPage.gradeExcellent', tone: 'excellent' }
  }
  if (score >= 75) {
    return { key: 'overviewPage.gradeGood', tone: 'good' }
  }
  if (score >= 60) {
    return { key: 'overviewPage.gradeFair', tone: 'fair' }
  }
  return { key: 'overviewPage.gradeAttention', tone: 'attention' }
})

const statusSlices = computed(() => {
  const total = counts.value.total ?? 0
  const offline = counts.value.offline ?? 0
  const run = counts.value.run ?? 0
  const stopped = counts.value.stopped ?? 0
  const rest = Math.max(0, total - offline - run - stopped)
  const items: { key: string; label: string; value: number; color: string }[] = [
    { key: 'run', label: t('realtimePage.run'), value: run, color: STATUS.run },
    { key: 'stop', label: t('realtimePage.stop'), value: stopped, color: STATUS.stop },
    { key: 'offline', label: t('realtimePage.offline'), value: offline, color: STATUS.offline },
  ]
  if (rest > 0) {
    items.push({ key: 'rest', label: t('overviewPage.statusOther'), value: rest, color: STATUS.rest })
  }
  return items.map((item) => ({ ...item, pct: percent(item.value, total) }))
})

const todayPeak = computed(() => seriesPeak(todayData.value))
const weekPeak = computed(() => seriesPeak(weekData.value))
const liveOnline = computed(() => counts.value.online ?? 0)

function tickClock() {
  const now = dayjs()
  clockTime.value = now.format('HH:mm:ss')
  clockDate.value = String(locale.value).startsWith('zh')
    ? now.format('M月D日')
    : now.format('MMM D, YYYY')
}

function tooltipStyle() {
  const tokens = omesTokens.value
  return {
    backgroundColor: tokens.colorBgContainer,
    borderColor: tokens.colorBorder,
    textStyle: { color: tokens.colorText, fontSize: 12 },
  }
}

function buildCountBarOption(): echarts.EChartsOption {
  const tokens = omesTokens.value
  const slices = statusSlices.value
  const peak = slices.reduce((max, item) => Math.max(max, item.value), 0)
  return {
    animation: false,
    tooltip: { trigger: 'axis', ...tooltipStyle() },
    grid: { left: 4, right: 16, top: 8, bottom: 4, containLabel: true },
    xAxis: {
      type: 'value',
      min: 0,
      max: peak <= 0 ? 4 : undefined,
      minInterval: 1,
      splitNumber: 3,
      axisLabel: { color: tokens.colorTextQuaternary, fontSize: 11 },
      splitLine: { lineStyle: { color: tokens.colorBorderTertiary } },
    },
    yAxis: {
      type: 'category',
      data: slices.map((item) => item.label),
      inverse: true,
      axisTick: { show: false },
      axisLine: { lineStyle: { color: tokens.colorBorderSecondary } },
      axisLabel: { color: tokens.colorTextQuaternary, fontSize: 12 },
    },
    series: [
      {
        name: t('overviewPage.countTitle'),
        type: 'bar',
        barWidth: 14,
        data: slices.map((item) => ({
          value: item.value,
          itemStyle: { color: item.color, borderRadius: [0, 4, 4, 0] },
        })),
      },
    ],
  }
}

function buildStatusOption(): echarts.EChartsOption {
  const tokens = omesTokens.value
  const slices = statusSlices.value.filter((item) => item.value > 0)
  const data = slices.length
    ? slices.map((item) => ({
        value: item.value,
        name: item.label,
        itemStyle: { color: item.color },
      }))
    : [{ value: 1, name: t('overviewPage.gradeEmpty'), itemStyle: { color: tokens.colorBorderSecondary } }]
  return {
    animation: false,
    tooltip: { trigger: 'item', ...tooltipStyle() },
    series: [
      {
        name: t('overviewPage.statusTitle'),
        type: 'pie',
        radius: ['62%', '82%'],
        center: ['50%', '50%'],
        padAngle: slices.length > 1 ? 2 : 0,
        label: { show: false },
        data,
      },
    ],
  }
}

function buildLineOption(
  name: string,
  data: TrendPoint[],
  range: { start: Date; end: Date } | null,
  timeFormat: string,
): echarts.EChartsOption {
  const tokens = omesTokens.value
  const peak = data.reduce((max, item) => Math.max(max, item[1]), 0)
  return {
    animation: false,
    color: [STATUS.online],
    tooltip: {
      trigger: 'axis',
      confine: true,
      ...tooltipStyle(),
      formatter: (params: unknown) => {
        const rows = (Array.isArray(params) ? params : [params]) as {
          axisValue?: string | number
          marker?: string
          seriesName?: string
          value?: number | [string | number, number]
        }[]
        const first = rows[0]
        if (!first) {
          return ''
        }
        const body = rows.map((row) => {
          const raw = Array.isArray(row.value) ? row.value[1] : row.value
          return `${row.marker ?? ''}${row.seriesName ?? name}  ${formatCount(Number(raw) || 0)}`
        })
        return `${dayjs(first.axisValue).format(timeFormat)}<br/>${body.join('<br/>')}`
      },
    },
    grid: { left: 8, right: 16, top: 12, bottom: 4, containLabel: true },
    xAxis: {
      type: 'time',
      min: range?.start,
      max: range?.end,
      axisLine: { lineStyle: { color: tokens.colorBorderSecondary } },
      axisLabel: {
        color: tokens.colorTextQuaternary,
        fontSize: 11,
        hideOverlap: true,
        formatter: (value: number) => dayjs(value).format(timeFormat),
      },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: peak <= 0 ? 4 : undefined,
      minInterval: 1,
      splitNumber: 4,
      axisLabel: { color: tokens.colorTextQuaternary, fontSize: 11 },
      splitLine: { lineStyle: { color: tokens.colorBorderTertiary } },
    },
    series: [
      {
        name,
        type: 'line',
        smooth: true,
        showSymbol: false,
        lineStyle: { width: 2 },
        areaStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: 'rgba(14, 165, 233, 0.28)' },
            { offset: 1, color: 'rgba(14, 165, 233, 0.02)' },
          ]),
        },
        data,
      },
    ],
  }
}

function paintCharts() {
  countChart?.setOption(buildCountBarOption(), true)
  statusChart?.setOption(buildStatusOption(), true)
  todayChart?.setOption(buildLineOption(t('overviewPage.trendSeries'), todayData.value, todayRange, 'HH:mm'), true)
  trendChart?.setOption(buildLineOption(t('overviewPage.trendSeries'), weekData.value, weekRange, 'M/D'), true)
}

function canInitChart(el: HTMLElement | null): el is HTMLElement {
  return Boolean(el && el.clientWidth > 0 && el.clientHeight > 0)
}

function initCharts() {
  let created = false
  if (canInitChart(countChartRef.value) && !countChart) {
    countChart = echarts.init(countChartRef.value)
    created = true
  }
  if (canInitChart(todayChartRef.value) && !todayChart) {
    todayChart = echarts.init(todayChartRef.value)
    created = true
  }
  if (canInitChart(statusChartRef.value) && !statusChart) {
    statusChart = echarts.init(statusChartRef.value)
    created = true
  }
  if (canInitChart(trendChartRef.value) && !trendChart) {
    trendChart = echarts.init(trendChartRef.value)
    created = true
  }
  if (created) {
    paintCharts()
  }
}

function ensureChartsReady(): Promise<void> {
  return new Promise((resolve) => {
    let attempts = 0
    const tick = () => {
      initCharts()
      attempts += 1
      if ((countChart && todayChart && statusChart && trendChart) || attempts >= 60) {
        resizeCharts()
        resolve()
        return
      }
      window.requestAnimationFrame(tick)
    }
    tick()
  })
}

function resizeCharts() {
  countChart?.resize()
  todayChart?.resize()
  statusChart?.resize()
  trendChart?.resize()
}

function trendDateRange(daysBack: number) {
  const end = dayjs().endOf('day')
  const start = daysBack === 0 ? dayjs().startOf('day') : dayjs().subtract(daysBack, 'day').startOf('day')
  return {
    start: start.toDate(),
    end: end.toDate(),
    startDate: start.format('YYYY-MM-DD HH:mm:ss'),
    endDate: end.format('YYYY-MM-DD HH:mm:ss'),
  }
}

async function loadCounts(silent = false) {
  if (countLock.value) {
    return
  }
  countLock.value = true
  if (!silent) {
    countLoading.value = true
  }
  try {
    counts.value = (await fetchEquipRealtimeCount(selectedWorkshop.value?.selfCode)) || {}
    countChart?.setOption(buildCountBarOption(), true)
    statusChart?.setOption(buildStatusOption(), true)
  } catch {
    if (!silent) {
      message.error(t('overviewPage.loadCountFailed'))
    }
  } finally {
    countLock.value = false
    if (!silent) {
      countLoading.value = false
    }
  }
}

async function loadToday(silent = false) {
  if (todayLock.value || !todayChart) {
    return
  }
  todayLock.value = true
  if (!silent) {
    todayLoading.value = true
  }
  try {
    const range = trendDateRange(0)
    todayRange = { start: range.start, end: range.end }
    const result = await fetchEquipOnlineTrend(
      selectedWorkshop.value?.selfCode,
      range.startDate,
      range.endDate,
      false,
    )
    todayData.value = (result || []).map((item) => [item.time ?? '', item.num ?? 0])
    todayChart.setOption(buildLineOption(t('overviewPage.trendSeries'), todayData.value, todayRange, 'HH:mm'), true)
  } catch {
    if (!silent) {
      message.error(t('overviewPage.loadTrendFailed'))
    }
  } finally {
    todayLock.value = false
    if (!silent) {
      todayLoading.value = false
    }
  }
}

async function loadTrend(silent = false) {
  if (trendLock.value || !trendChart) {
    return
  }
  trendLock.value = true
  if (!silent) {
    trendLoading.value = true
  }
  try {
    const range = trendDateRange(6)
    weekRange = { start: range.start, end: range.end }
    const result = await fetchEquipOnlineTrend(
      selectedWorkshop.value?.selfCode,
      range.startDate,
      range.endDate,
    )
    weekData.value = (result || []).map((item) => [item.time ?? '', item.num ?? 0])
    trendChart.setOption(buildLineOption(t('overviewPage.trendSeries'), weekData.value, weekRange, 'M/D'), true)
  } catch {
    if (!silent) {
      message.error(t('overviewPage.loadTrendFailed'))
    }
  } finally {
    trendLock.value = false
    if (!silent) {
      trendLoading.value = false
    }
  }
}

function alarmRecordKey(list: AlarmMessageRecord[], total: number) {
  return `${total}|${list
    .map((item) => [item.id, item.readStatus ?? '', item.title ?? '', item.context ?? '', item.createdTime ?? ''].join('\u001f'))
    .join('\u001e')}`
}

function applyAlarmPage(records: AlarmMessageRecord[], total: number) {
  const nextKey = alarmRecordKey(records, total)
  if (nextKey === alarmKey) {
    return
  }
  const hadRows = alarmData.value.length > 0
  const known = new Map(alarmData.value.map((item) => [item.id, item]))
  const arrived: string[] = []
  alarmData.value = records.map((record) => {
    const current = known.get(record.id)
    if (!current) {
      if (hadRows) {
        arrived.push(record.id)
      }
      return record
    }
    current.readStatus = record.readStatus
    current.title = record.title
    current.context = record.context
    current.createdTime = record.createdTime
    return current
  })
  alarmTotal.value = total
  alarmKey = nextKey
  if (!arrived.length) {
    return
  }
  freshAlarmIds.value = arrived
  if (freshAlarmTimer) {
    clearTimeout(freshAlarmTimer)
  }
  freshAlarmTimer = setTimeout(() => {
    freshAlarmIds.value = []
    freshAlarmTimer = null
  }, 700)
}

async function loadAlarms(silent = false) {
  if (alarmLock) {
    return
  }
  alarmLock = true
  if (!silent) {
    alarmLoading.value = true
  }
  try {
    const result = await fetchAlarmMessagePage(1, ALARM_PAGE_SIZE)
    applyAlarmPage(result?.records ?? [], result?.total ?? 0)
  } catch {
    if (!silent) {
      message.error(t('overviewPage.loadAlarmFailed'))
    }
  } finally {
    alarmLock = false
    if (!silent) {
      alarmLoading.value = false
    }
  }
}

async function refreshAll(options: { silent?: boolean } = {}) {
  const silent = options.silent === true
  await Promise.all([loadCounts(silent), loadToday(silent), loadTrend(silent), loadAlarms(silent)])
}

function onWorkshopChange() {
  void refreshAll()
}

function formatAlarmTime(record: AlarmMessageRecord) {
  if (!record.createdTime) {
    return ''
  }
  const value = dayjs(record.createdTime)
  if (!value.isValid()) {
    return ''
  }
  return value.isSame(dayjs(), 'day') ? value.format('HH:mm') : value.format('MM-DD HH:mm')
}

function alarmTitle(record: AlarmMessageRecord) {
  return record.title?.trim() || record.context?.trim() || '—'
}

function alarmContext(record: AlarmMessageRecord) {
  if (!record.title?.trim()) {
    return ''
  }
  return record.context?.trim() || ''
}

async function onMarkRead(record: AlarmMessageRecord) {
  if (!record.id || record.readStatus !== 0) {
    return
  }
  record.readStatus = 1
  try {
    await markAlarmMessageRead(record.id)
    record.readStatus = 1
    alarmKey = alarmRecordKey(alarmData.value, alarmTotal.value)
  } catch {
    record.readStatus = 0
    alarmKey = alarmRecordKey(alarmData.value, alarmTotal.value)
    message.error(t('overviewPage.markReadFailed'))
  }
}

function openAlarms() {
  void router.push(ALARM_ROUTE)
}

function startPolling() {
  stopPolling()
  pollTimer = setInterval(() => {
    if (document.visibilityState === 'hidden') {
      return
    }
    void refreshAll({ silent: true })
  }, POLL_MS)
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function onVisibilityChange() {
  if (document.visibilityState === 'visible') {
    void refreshAll({ silent: true })
  }
}

watch([variant, locale], () => {
  paintCharts()
})

onMounted(async () => {
  tickClock()
  clockTimer = setInterval(tickClock, 1000)
  document.addEventListener('visibilitychange', onVisibilityChange)
  await nextTick()
  await ensureChartsReady()
  resizeObserver = new ResizeObserver(() => {
    initCharts()
    resizeCharts()
  })
  for (const el of [countChartRef.value, todayChartRef.value, statusChartRef.value, trendChartRef.value, pageRef.value]) {
    if (el) {
      resizeObserver.observe(el)
    }
  }
  await refreshAll()
  startPolling()
})

onUnmounted(() => {
  stopPolling()
  if (clockTimer) {
    clearInterval(clockTimer)
    clockTimer = null
  }
  if (freshAlarmTimer) {
    clearTimeout(freshAlarmTimer)
    freshAlarmTimer = null
  }
  document.removeEventListener('visibilitychange', onVisibilityChange)
  resizeObserver?.disconnect()
  countChart?.dispose()
  todayChart?.dispose()
  statusChart?.dispose()
  trendChart?.dispose()
  countChart = null
  todayChart = null
  statusChart = null
  trendChart = null
})
</script>

<template>
  <div ref="pageRef" class="overview-page admin-page">
    <header class="overview-top overview-panel">
      <div class="overview-top__brand">
        <span class="overview-top__mark">
          <DashboardOutlined />
        </span>
        <div>
          <h1>{{ t('overviewPage.pageTitle') }}</h1>
          <p class="overview-live">
            <i />
            {{ t('overviewPage.subtitle') }}
          </p>
        </div>
      </div>
      <div class="overview-top__tools">
        <div class="overview-clock">
          <span>{{ clockDate }}</span>
          <strong>{{ clockTime }}</strong>
        </div>
        <WorkshopTreeSelect
          v-model="selectedWorkshop"
          class="overview-workshop-select"
          @change="onWorkshopChange"
        />
        <a-tooltip :title="t('overviewPage.refresh')">
          <a-button size="small" :loading="countLoading || todayLoading || trendLoading" @click="refreshAll()">
            <ReloadOutlined />
          </a-button>
        </a-tooltip>
      </div>
    </header>

    <section class="overview-row">
      <article class="overview-card overview-panel">
        <h2>{{ t('overviewPage.scoreTitle') }}</h2>
        <a-spin :spinning="countLoading">
          <div class="overview-card__body overview-card__body--score">
            <div class="overview-ring" :style="{ '--p': `${rates.score}%` }">
              <strong>{{ rates.score }}<small>%</small></strong>
              <span :class="`overview-ring__grade overview-ring__grade--${grade.tone}`">{{ t(grade.key) }}</span>
            </div>
            <div class="overview-metrics overview-metrics--compact">
              <div>
                <span>{{ t('overviewPage.rateOnline') }}</span>
                <strong>{{ rates.online }}%</strong>
              </div>
              <div>
                <span>{{ t('overviewPage.rateRun') }}</span>
                <strong>{{ rates.run }}%</strong>
              </div>
              <div>
                <span>{{ t('overviewPage.rateNormal') }}</span>
                <strong>{{ rates.normal }}%</strong>
              </div>
            </div>
          </div>
        </a-spin>
      </article>

      <article class="overview-card overview-panel">
        <h2>{{ t('overviewPage.countTitle') }}</h2>
        <a-spin :spinning="countLoading">
          <div class="overview-card__body">
            <div class="overview-metrics">
              <div>
                <span>{{ t('overviewPage.kpiTotal') }}</span>
                <strong>{{ formatCount(counts.total) }}<small v-if="unitLabel">{{ unitLabel }}</small></strong>
              </div>
              <div>
                <span>{{ t('overviewPage.kpiOnline') }}</span>
                <strong>{{ formatCount(counts.online) }}<small v-if="unitLabel">{{ unitLabel }}</small></strong>
              </div>
              <div>
                <span>{{ t('overviewPage.rateOnline') }}</span>
                <strong class="is-good">{{ rates.online }}%</strong>
              </div>
            </div>
            <div ref="countChartRef" class="overview-chart overview-chart--bar" />
          </div>
        </a-spin>
      </article>
    </section>

    <section class="overview-card overview-panel">
      <h2>{{ t('overviewPage.todayTitle') }}</h2>
      <a-spin :spinning="todayLoading">
        <div class="overview-card__body">
          <div class="overview-metrics">
            <div>
              <span>{{ t('overviewPage.currentOnline') }}</span>
              <strong>{{ formatCount(liveOnline) }}<small v-if="unitLabel">{{ unitLabel }}</small></strong>
            </div>
            <div>
              <span>{{ t('overviewPage.peakOnline') }}</span>
              <strong>{{ todayPeak == null ? '—' : formatCount(todayPeak) }}</strong>
            </div>
            <div>
              <span>{{ t('overviewPage.rateOnline') }}</span>
              <strong class="is-good">{{ rates.online }}%</strong>
            </div>
          </div>
          <div class="overview-chart-wrap">
            <div ref="todayChartRef" class="overview-chart overview-chart--line" />
            <p v-if="!todayLoading && !todayData.length" class="overview-chart__empty">
              {{ t('overviewPage.gradeEmpty') }}
            </p>
          </div>
        </div>
      </a-spin>
    </section>

    <section class="overview-split">
      <article class="overview-card overview-panel">
        <h2>{{ t('overviewPage.alarmTitle') }}</h2>
        <a-spin :spinning="alarmLoading">
          <div class="overview-alarm">
            <div class="overview-metrics overview-metrics--compact">
              <div>
                <span>{{ t('overviewPage.alarmDevices') }}</span>
                <strong :class="{ 'is-alert': (counts.alarm ?? 0) > 0 }">{{ formatCount(counts.alarm) }}</strong>
              </div>
              <div>
                <span>{{ t('overviewPage.alarmMessages') }}</span>
                <strong>{{ formatCount(alarmTotal) }}</strong>
              </div>
            </div>
            <div class="overview-alarm__list">
              <h3>{{ t('overviewPage.recentAlarms') }}</h3>
              <div
                v-for="item in alarmData"
                :key="item.id"
                class="overview-alarm__item"
                :class="{ 'is-unread': item.readStatus === 0, 'is-fresh': freshAlarmIds.includes(item.id) }"
              >
                <AlertOutlined />
                <time>{{ formatAlarmTime(item) }}</time>
                <div class="overview-alarm__text">
                  <strong>{{ alarmTitle(item) }}</strong>
                  <span v-if="alarmContext(item)">{{ alarmContext(item) }}</span>
                </div>
                <a-tooltip v-if="item.readStatus === 0" :title="t('overviewPage.markRead')">
                  <a-button type="link" size="small" @click="onMarkRead(item)">
                    <CheckOutlined />
                  </a-button>
                </a-tooltip>
              </div>
              <a-empty
                v-if="!alarmData.length"
                :image="Empty.PRESENTED_IMAGE_SIMPLE"
                :description="t('overviewPage.alarmEmpty')"
              />
              <a-button block class="overview-alarm__more" @click="openAlarms">
                {{ t('overviewPage.viewAllAlarms') }}
              </a-button>
            </div>
          </div>
        </a-spin>
      </article>

      <article class="overview-card overview-panel">
        <h2>{{ t('overviewPage.statusTitle') }}</h2>
        <a-spin :spinning="countLoading">
          <div class="overview-card__body overview-card__body--status">
            <div class="overview-donut">
              <div ref="statusChartRef" class="overview-chart overview-chart--donut" />
              <div class="overview-donut__center">
                <strong>{{ formatCount(counts.total) }}</strong>
                <span>{{ t('overviewPage.centerTotal') }}</span>
              </div>
            </div>
            <ul class="overview-legend">
              <li v-for="item in statusSlices" :key="item.key">
                <i :style="{ background: item.color }" />
                <span>{{ item.label }}</span>
                <b>{{ formatCount(item.value) }}</b>
                <em>({{ item.pct }}%)</em>
              </li>
            </ul>
          </div>
        </a-spin>
      </article>
    </section>

    <section class="overview-card overview-panel">
      <div class="overview-card__head">
        <h2>{{ t('overviewPage.weekTitle') }}</h2>
        <div class="overview-callout">
          <span>{{ t('overviewPage.currentOnline') }}</span>
          <strong>{{ formatCount(liveOnline) }}<small v-if="unitLabel">{{ unitLabel }}</small></strong>
          <em>{{ t('overviewPage.peakOnline') }} {{ weekPeak == null ? '—' : formatCount(weekPeak) }}</em>
        </div>
      </div>
      <a-spin :spinning="trendLoading">
        <div class="overview-chart-wrap">
          <div ref="trendChartRef" class="overview-chart overview-chart--week" />
          <p v-if="!trendLoading && !weekData.length" class="overview-chart__empty">
            {{ t('overviewPage.gradeEmpty') }}
          </p>
        </div>
      </a-spin>
    </section>
  </div>
</template>
