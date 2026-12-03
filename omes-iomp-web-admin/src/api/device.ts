import { get, post, postPage } from '@/api/request'
import type { IdsPayload } from '@/types/api'
import type { EquipGwBinding } from '@/types/equip-config'

export interface WorkshopNode {
  id: string
  name: string
  selfCode: string
  code?: string
  pcode?: string
  lng?: string | number | null
  lat?: string | number | null
  address?: string | null
  children?: WorkshopNode[]
}

export interface EquipAttrItem {
  name?: string
  value?: unknown
  unit?: string
  map?: string
}

export interface EquipControlItem {
  name?: string
  map?: string
  type?: number
  unit?: string
  min?: string | number
  max?: string | number
  value?: unknown
}

export interface EquipRecord {
  id: string
  name?: string
  selfCode?: string
  type?: string | number
  typeDesc?: string
  /** 所属产品图片，分页/详情由后端按产品回填 */
  productImage?: string
  modelId?: string
  modelName?: string
  enableDate?: string
  createTime?: string
  workshopCode?: string
  healthTemplateId?: string | null
  workshop?: {
    name?: string
    selfCode?: string
    lng?: string | number | null
    lat?: string | number | null
    address?: string | null
  }
  config?: EquipGwBinding
  onlineState?: number
  runState?: number
  alarmState?: number
  onlineChangeTime?: string
  runChangeTime?: string
  alarmChangeTime?: string
  alarmTexts?: string[]
  attrs?: EquipAttrItem[]
  /** 属性全长。列表接口 attrs 只带前 4 个 */
  attrTotal?: number
  controls?: EquipControlItem[]
}

export type EquipRealtimeState = '' | 'online' | 'offline' | 'run' | 'stop' | 'alarm'

export interface EquipRealtimeQuery {
  workshopCode?: string | null
  name?: string
  selfCode?: string
  type?: string | number
  state?: EquipRealtimeState
  page?: number
  pageSize?: number
  needWorkshopCascade?: boolean
}

export interface SceneMapPoint {
  sceneCode: string
  sceneName: string
  lng: number
  lat: number
  total: number
  online: number
  offline: number
  running: number
  stopped: number
  alarm: number
  /** 聚合点内的设备台数。单个场景不返回，设备数看 total。 */
  devices?: number
  clustered?: boolean
}

export interface MapBounds {
  minLng: number
  minLat: number
  maxLng: number
  maxLat: number
}

export interface EquipRealtimeListResult {
  records: EquipRecord[]
  total: number
  totalExact: boolean
}

export interface EquipCountResult {
  total?: number
  online?: number
  offline?: number
  alarm?: number
  run?: number
  /** 在线且停止 */
  stop?: number
  /** 在线且非运行，概览继续用这个字段 */
  stopped?: number
}

export interface ProductOption {
  id?: string
  code?: string
  name?: string
}

export type { HealthRuleTemplate as HealthTemplate } from '@/api/equip-health'

export function fetchWorkshopTree() {
  return get<WorkshopNode[]>('/workshop/selectTree')
}

export function saveWorkshop(data: Partial<WorkshopNode>) {
  return post<boolean>('/workshop/addOrUpdate', data)
}

export function deleteWorkshops(ids: string[]) {
  return post<boolean>('/workshop/delete', { ids } satisfies IdsPayload)
}

export function fetchEquipPage(params: Record<string, unknown>) {
  return postPage<EquipRecord>('/equip/selectByPage', params)
}

export async function fetchEquipRealtimeList(query: EquipRealtimeQuery = {}): Promise<EquipRealtimeListResult> {
  const result = await postPage<EquipRecord>('/equip/selectRealtimePage', {
    page: query.page ?? 1,
    pageSize: query.pageSize ?? 20,
    needWorkshopCascade: query.needWorkshopCascade !== false,
    workshopCode: query.workshopCode,
    name: query.name,
    selfCode: query.selfCode,
    type: query.type,
    state: query.state || '',
  })
  return {
    records: result?.records ?? [],
    total: result?.total ?? 0,
    totalExact: result?.totalExact !== false,
  }
}

/** KPI。条件与列表相同，不带 state。 */
export function fetchEquipRealtimeCount(query: EquipRealtimeQuery = {}) {
  return post<EquipCountResult>('/equip/countRealtime', {
    needWorkshopCascade: true,
    workshopCode: query.workshopCode ?? null,
    name: query.name,
    selfCode: query.selfCode,
    type: query.type,
  })
}

/** 地图点：一个有经纬度的场景一条，不返回设备明细。 */
export function fetchSceneMap(query: EquipRealtimeQuery = {}, bounds?: MapBounds | null) {
  return post<SceneMapPoint[]>('/equip/selectSceneMap', {
    needWorkshopCascade: query.needWorkshopCascade !== false,
    workshopCode: query.workshopCode ?? null,
    name: query.name,
    selfCode: query.selfCode,
    type: query.type,
    minLng: bounds?.minLng,
    minLat: bounds?.minLat,
    maxLng: bounds?.maxLng,
    maxLat: bounds?.maxLat,
  })
}

export function fetchEquipById(id: string) {
  return get<EquipRecord>('/equip/selectById', { id })
}

export function saveEquip(data: EquipRecord) {
  return post<boolean>('/equip/addOrUpdate', data)
}

export function deleteEquips(ids: string[]) {
  return post<boolean>('/equip/delete', { ids } satisfies IdsPayload)
}

export function fetchEquipTypes() {
  return get<Record<string, string>>('/equip/equipType')
}

export function fetchProductListAll() {
  return get<ProductOption[]>('/product/listAll')
}

export { fetchHealthRuleTemplates as fetchHealthTemplates } from '@/api/equip-health'

export function fetchEquipAlarmLevels() {
  return get<{ id: string; name: string }[]>('/equip/alarmLevels')
}

export function fetchEquipConfig(equipId: string) {
  return get<EquipGwBinding>('/equip/queryEquipConfig', { equipId })
}

export function saveEquipConfig(payload: EquipGwBinding) {
  return post<boolean>('/equip/setEquipConfig', payload)
}

export function fetchEquipRealtimeById(id: string) {
  return get<EquipRecord>('/equip/selectRealtimeById', { id })
}
