import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createComment,
  createPost,
  fetchPostRouting,
  fetchPosts,
  fetchRoutePendingStatus,
  startRoutePending,
} from '../api/posts'
import type { PostCreatePayload } from '../api/types'

export function usePosts(pollMs = 5000) {
  return useQuery({
    queryKey: ['posts'],
    queryFn: () => fetchPosts(100),
    refetchInterval: pollMs,
  })
}

export function usePostRouting(postId: string | null) {
  return useQuery({
    queryKey: ['post-routing', postId],
    queryFn: () => fetchPostRouting(postId!),
    enabled: Boolean(postId),
  })
}

export function useRoutePendingStatus() {
  return useQuery({
    queryKey: ['route-pending-status'],
    queryFn: fetchRoutePendingStatus,
    refetchInterval: (query) => (query.state.data?.running ? 2000 : false),
  })
}

export function useStartRoutePending() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (paceSeconds: number = 2.0) => startRoutePending(paceSeconds),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['route-pending-status'] })
      qc.invalidateQueries({ queryKey: ['posts'] })
      qc.invalidateQueries({ queryKey: ['metrics'] })
    },
  })
}

export function useCreatePost() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (vars: {
      payload: PostCreatePayload
      sync?: boolean
      idempotencyKey?: string
    }) => createPost(vars.payload, { sync: vars.sync, idempotencyKey: vars.idempotencyKey }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['posts'] })
      qc.invalidateQueries({ queryKey: ['metrics'] })
    },
  })
}

export function useCreateComment() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (vars: { postId: string; agent_id: string; text: string }) =>
      createComment(vars.postId, { agent_id: vars.agent_id, text: vars.text }),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: ['posts'] })
      qc.invalidateQueries({ queryKey: ['agent-inbox', vars.agent_id] })
      qc.invalidateQueries({ queryKey: ['metrics'] })
    },
  })
}
