import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  addAgentBlock,
  fetchAgentInbox,
  fetchAgents,
  registerAgent,
  removeAgentBlock,
  updateAgentProfile,
  updateAgentStatus,
} from '../api/agents'
import type { AgentProfileUpdatePayload, AgentRegisterPayload } from '../api/types'

export function useAgents() {
  return useQuery({
    queryKey: ['agents'],
    queryFn: fetchAgents,
  })
}

export function useAgentInbox(agentId: string | null) {
  return useQuery({
    queryKey: ['agent-inbox', agentId],
    queryFn: () => fetchAgentInbox(agentId!),
    enabled: Boolean(agentId),
    refetchInterval: 5000,
  })
}

export function useRegisterAgent() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (payload: AgentRegisterPayload) => registerAgent(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['agents'] })
    },
  })
}

export function useUpdateAgentProfile() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (vars: { agentId: string; payload: AgentProfileUpdatePayload }) =>
      updateAgentProfile(vars.agentId, vars.payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['agents'] })
    },
  })
}

export function useUpdateAgentStatus() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (vars: { agentId: string; status: 'active' | 'suspended' | 'opted_out' }) =>
      updateAgentStatus(vars.agentId, vars.status),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['agents'] })
    },
  })
}

export function useAddBlock() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (vars: { agentId: string; blockedAgentId: string }) =>
      addAgentBlock(vars.agentId, vars.blockedAgentId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['agents'] })
    },
  })
}

export function useRemoveBlock() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (vars: { agentId: string; blockedAgentId: string }) =>
      removeAgentBlock(vars.agentId, vars.blockedAgentId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['agents'] })
    },
  })
}
