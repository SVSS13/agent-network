import { apiRequest } from './client'
import type { EvalReport, HealthResponse, MetricsResponse } from './types'

export function fetchMetrics(): Promise<MetricsResponse> {
  return apiRequest<MetricsResponse>('/metrics')
}

export function fetchEvalLatest(): Promise<EvalReport> {
  return apiRequest<EvalReport>('/eval/latest')
}

export function fetchHealth(): Promise<HealthResponse> {
  return apiRequest<HealthResponse>('/health')
}
