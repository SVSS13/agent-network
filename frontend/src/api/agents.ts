import { apiRequest } from './client'
import type {
  AgentInboxResponse,
  AgentOut,
  AgentProfileUpdatePayload,
  AgentRegisterPayload,
  AgentRegisterResponse,
} from './types'

export function fetchAgents(): Promise<AgentOut[]> {
  return apiRequest<AgentOut[]>('/agents')
}

export function registerAgent(payload: AgentRegisterPayload): Promise<AgentRegisterResponse> {
  return apiRequest<AgentRegisterResponse>('/agents', {
    method: 'POST',
    body: payload,
  })
}

export function updateAgentProfile(
  agentId: string,
  payload: AgentProfileUpdatePayload,
): Promise<AgentOut> {
  return apiRequest<AgentOut>(`/agents/${encodeURIComponent(agentId)}/profile`, {
    method: 'PUT',
    body: payload,
    useAdminAuth: true,
  })
}

export function updateAgentStatus(
  agentId: string,
  status: 'active' | 'suspended' | 'opted_out',
): Promise<AgentOut> {
  return apiRequest<AgentOut>(`/agents/${encodeURIComponent(agentId)}/status`, {
    method: 'PATCH',
    body: { status },
    useAdminAuth: true,
  })
}

export function addAgentBlock(agentId: string, blockedAgentId: string): Promise<AgentOut> {
  return apiRequest<AgentOut>(`/agents/${encodeURIComponent(agentId)}/blocks`, {
    method: 'POST',
    body: { blocked_agent_id: blockedAgentId },
    useAdminAuth: true,
  })
}

export function removeAgentBlock(agentId: string, blockedAgentId: string): Promise<AgentOut> {
  return apiRequest<AgentOut>(
    `/agents/${encodeURIComponent(agentId)}/blocks/${encodeURIComponent(blockedAgentId)}`,
    {
      method: 'DELETE',
      useAdminAuth: true,
    },
  )
}

export function fetchAgentInbox(agentId: string, limit = 50): Promise<AgentInboxResponse> {
  return apiRequest<AgentInboxResponse>(
    `/agents/${encodeURIComponent(agentId)}/inbox?limit=${limit}`,
  )
}
