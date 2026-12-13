import { apiRequest } from './client'
import type { EvalReport, HealthResponse, HeldoutResponse, MetricsResponse } from './types'

export function fetchMetrics(): Promise<MetricsResponse> {
  return apiRequest<MetricsResponse>('/metrics')
}

export function fetchEvalLatest(): Promise<EvalReport> {
  return apiRequest<EvalReport>('/eval/latest')
}

export function fetchHeldoutEval(): Promise<HeldoutResponse> {
  return apiRequest<HeldoutResponse>('/eval/heldout')
}

export function fetchHealth(): Promise<HealthResponse> {
  return apiRequest<HealthResponse>('/health')
}
