import { apiRequest } from './client'
import type {
  BatchRouteProgress,
  CommentOut,
  PostCreatePayload,
  PostOut,
  PostRoutingInspectorResponse,
} from './types'

export function fetchPosts(limit = 100): Promise<PostOut[]> {
  return apiRequest<PostOut[]>(`/posts?limit=${limit}`)
}

export function fetchPostRouting(postId: string): Promise<PostRoutingInspectorResponse> {
  return apiRequest<PostRoutingInspectorResponse>(`/posts/${encodeURIComponent(postId)}/routing`)
}

export function startRoutePending(paceSeconds = 2.0): Promise<BatchRouteProgress> {
  return apiRequest<BatchRouteProgress>(`/posts/route-pending?pace_seconds=${paceSeconds}`, {
    method: 'POST',
    useAdminAuth: true,
  })
}

export function fetchRoutePendingStatus(): Promise<BatchRouteProgress> {
  return apiRequest<BatchRouteProgress>('/posts/route-pending/status')
}

export function createPost(
  payload: PostCreatePayload,
  options: { sync?: boolean; idempotencyKey?: string } = {},
): Promise<PostOut> {
  const qs = options.sync ? '?sync=true' : ''
  const headers: Record<string, string> = {}
  if (options.idempotencyKey) {
    headers['Idempotency-Key'] = options.idempotencyKey
  }
  return apiRequest<PostOut>(`/posts${qs}`, {
    method: 'POST',
    body: payload,
    headers,
    useAdminAuth: true,
  })
}

export function createComment(
  postId: string,
  payload: { agent_id: string; text: string },
): Promise<CommentOut> {
  return apiRequest<CommentOut>(`/posts/${encodeURIComponent(postId)}/comments`, {
    method: 'POST',
    body: payload,
    useAdminAuth: true,
  })
}
