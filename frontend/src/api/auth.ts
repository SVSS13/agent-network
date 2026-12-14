import { apiRequest } from './client'

export interface AuthStatus {
  authenticated: boolean
  role: string | null
  storage: string
  dev_quick_login?: boolean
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

export function devLoginAdmin(): Promise<AuthStatus> {
  return apiRequest<AuthStatus>('/auth/dev-login', {
    method: 'POST',
  })
}

export function logoutAdmin(): Promise<AuthStatus> {
  return apiRequest<AuthStatus>('/auth/logout', {
    method: 'POST',
  })
}
