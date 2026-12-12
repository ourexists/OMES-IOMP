import { get, post } from '@/api/request'
import type { SystemConfigRecord } from '@/types/system-config'

export function fetchSystemConfig() {
  return get<SystemConfigRecord>('/systemConfig/get')
}

export function saveSystemConfig(data: SystemConfigRecord) {
  return post<boolean>('/systemConfig/save', data)
}

export function fetchAiSystemConfig() {
  return get<SystemConfigRecord>('/systemConfig/ai')
}

export function saveAiSystemConfig(data: SystemConfigRecord) {
  return post<boolean>('/systemConfig/ai', data)
}
