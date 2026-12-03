import { post } from '@/api/request'
import type { EquipTrendPoint } from '@/api/overview'

export interface EquipStateSnapshotQuery {
  startDate: string
  endDate: string
  workshopCode?: string | null
  onlineState?: number
  runState?: number
  alarmState?: number
  countType?: number
}

export function fetchEquipStateSnapshotTrend(query: EquipStateSnapshotQuery) {
  return post<EquipTrendPoint[]>('/equipStateSnapshot/countNumByTime', {
    needWorkshopCascade: true,
    ...query,
  })
}

export async function fetchScreenHealthSummary(workshopCode?: string | null): Promise<HealthSummary> {
  const statTime = new Date()
  statTime.setHours(0, 0, 0, 0)
  const summary = await post<HealthSummary>('/equipHealth/summarize', {
    statTime: formatStatTime(statTime),
    workshopCode: workshopCode || null,
    needWorkshopCascade: true,
  })
  return {
    healthy: summary?.healthy ?? 0,
    attention: summary?.attention ?? 0,
    warning: summary?.warning ?? 0,
    fault: summary?.fault ?? 0,
    avgScore: summary?.avgScore ?? null,
  }
}

function formatStatTime(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} 00:00:00`
}

export interface HealthSummary {
  healthy: number
  attention: number
  warning: number
  fault: number
  avgScore: number | null
}

