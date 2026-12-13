import { apiRequest } from './client'

export interface AuthStatus {
  authenticated: boolean
  role: string | null
  storage: string
}

export function fetchAuthMe(): Promise<AuthStatus> {
  return apiRequest<AuthStatus>('/auth/me')
}

export function loginAdmin(adminKey: string): Promise<AuthStatus> {
  return apiRequest<AuthStatus>('/auth/login', {
    method: 'POST',
    body: { admin_key: adminKey },
  })
}

export function logoutAdmin(): Promise<AuthStatus> {
  return apiRequest<AuthStatus>('/auth/logout', {
    method: 'POST',
  })
}
