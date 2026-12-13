import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { submitNotificationFeedback, type FeedbackEventType } from '../api/feedback'
import { fetchEvalLatest, fetchHealth, fetchHeldoutEval, fetchMetrics } from '../api/metrics'

export function useMetrics() {
  return useQuery({
    queryKey: ['metrics'],
    queryFn: fetchMetrics,
    refetchInterval: 10000,
  })
}

export function useEvalLatest() {
  return useQuery({
    queryKey: ['eval-latest'],
    queryFn: fetchEvalLatest,
  })
}

export function useHeldoutEval() {
  return useQuery({
    queryKey: ['eval-heldout'],
    queryFn: fetchHeldoutEval,
  })
}

export function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: fetchHealth,
    refetchInterval: 10000,
  })
}

export function useSubmitFeedback() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (vars: { notificationId: number; event: FeedbackEventType; agentId?: string }) =>
      submitNotificationFeedback(vars.notificationId, vars.event),
    onSuccess: (_data, vars) => {
      if (vars.agentId) {
        qc.invalidateQueries({ queryKey: ['agent-inbox', vars.agentId] })
      }
      qc.invalidateQueries({ queryKey: ['metrics'] })
    },
  })
}
