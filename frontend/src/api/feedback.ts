import { apiRequest } from './client'

export type FeedbackEventType = 'delivered' | 'opened' | 'commented' | 'ignored' | 'reported'

export function submitNotificationFeedback(
  notificationId: number,
  event: FeedbackEventType,
): Promise<{ id: number; notification_id: number; event: string; created_at: string }> {
  return apiRequest(`/notifications/${notificationId}/feedback`, {
    method: 'POST',
    body: { event },
    useAdminAuth: true,
  })
}
