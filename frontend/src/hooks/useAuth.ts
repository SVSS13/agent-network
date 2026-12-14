import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { devLoginAdmin, fetchAuthMe, loginAdmin, logoutAdmin } from '../api/auth'

export function useAuthStatus() {
  return useQuery({
    queryKey: ['auth-me'],
    queryFn: fetchAuthMe,
    staleTime: 30_000,
  })
}

export function useAdminLogin() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (adminKey: string) => loginAdmin(adminKey),
    onSuccess: (data) => {
      qc.setQueryData(['auth-me'], data)
    },
  })
}

export function useDevAdminLogin() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => devLoginAdmin(),
    onSuccess: (data) => {
      qc.setQueryData(['auth-me'], data)
    },
  })
}

export function useAdminLogout() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => logoutAdmin(),
    onSuccess: (data) => {
      qc.setQueryData(['auth-me'], data)
    },
  })
}
