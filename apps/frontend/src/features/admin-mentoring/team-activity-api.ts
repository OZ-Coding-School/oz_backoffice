import { infiniteQueryOptions, queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

import { teamKeys } from "./teams-api";

export type AdminRequest = components["schemas"]["AdminRequestResponse"];
export type AdminSession = components["schemas"]["AdminSessionResponse"];
export type AdminThread = components["schemas"]["AdminThreadResponse"];
export type AdminMessage = components["schemas"]["MessageResponse"];
export type SessionArtifact = components["schemas"]["ArtifactResponse"];

export const ACTIVITY_PAGE = 20;
const MESSAGE_PAGE = 50;

export const activityKeys = {
  requests: (cohortId: string, teamId: string) => ["admin-mentoring", "team-requests", cohortId, teamId] as const,
  sessions: (cohortId: string, teamId: string) => ["admin-mentoring", "team-sessions", cohortId, teamId] as const,
  session: (cohortId: string, sessionId: string) => ["admin-mentoring", "session", cohortId, sessionId] as const,
  note: (cohortId: string, sessionId: string) => ["admin-mentoring", "session", cohortId, sessionId, "note"] as const,
  artifacts: (cohortId: string, sessionId: string) =>
    ["admin-mentoring", "session", cohortId, sessionId, "artifacts"] as const,
  threads: (cohortId: string, teamId: string) => ["admin-mentoring", "team-threads", cohortId, teamId] as const,
  messages: (cohortId: string, threadId: string) => ["admin-mentoring", "messages", cohortId, threadId] as const,
};

/** 팀 신청 (최신순, 20개씩, offset) */
export function teamRequestsQuery(cohortId: string, teamId: string) {
  return infiniteQueryOptions({
    queryKey: activityKeys.requests(cohortId, teamId),
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/requests", {
          params: {
            path: { cohort_id: cohortId },
            query: { team_id: teamId, limit: ACTIVITY_PAGE, offset: pageParam },
          },
        }),
      ),
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + last.limit : undefined),
  });
}

/** 팀 세션 (20개씩, offset) */
export function teamSessionsQuery(cohortId: string, teamId: string) {
  return infiniteQueryOptions({
    queryKey: activityKeys.sessions(cohortId, teamId),
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/sessions", {
          params: {
            path: { cohort_id: cohortId },
            query: { team_id: teamId, limit: ACTIVITY_PAGE, offset: pageParam },
          },
        }),
      ),
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + last.limit : undefined),
  });
}

export function sessionQuery(cohortId: string, sessionId: string) {
  return queryOptions({
    queryKey: activityKeys.session(cohortId, sessionId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/sessions/{session_id}", {
          params: { path: { cohort_id: cohortId, session_id: sessionId } },
        }),
      ),
  });
}

/** 멘토 내부 메모 (운영진 조회만, A53) */
export function sessionNoteQuery(cohortId: string, sessionId: string) {
  return queryOptions({
    queryKey: activityKeys.note(cohortId, sessionId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/sessions/{session_id}/note", {
          params: { path: { cohort_id: cohortId, session_id: sessionId } },
        }),
      ),
  });
}

/** 녹화·전사본·스마트 메모 (A54) */
export function sessionArtifactsQuery(cohortId: string, sessionId: string) {
  return queryOptions({
    queryKey: activityKeys.artifacts(cohortId, sessionId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/sessions/{session_id}/artifacts", {
          params: { path: { cohort_id: cohortId, session_id: sessionId } },
        }),
      ),
  });
}

/** 이 팀의 채팅방 (운영진 열람, A57) */
export function teamThreadsQuery(cohortId: string, teamId: string) {
  return queryOptions({
    queryKey: activityKeys.threads(cohortId, teamId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/chat/threads", {
          params: { path: { cohort_id: cohortId }, query: { team_id: teamId, limit: 20 } },
        }),
      ),
  });
}

/** 방 메시지 (최신부터 50개씩, 커서 next_before) */
export function threadMessagesQuery(cohortId: string, threadId: string) {
  return infiniteQueryOptions({
    queryKey: activityKeys.messages(cohortId, threadId),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/chat/threads/{thread_id}/messages", {
          params: {
            path: { cohort_id: cohortId, thread_id: threadId },
            query: { limit: MESSAGE_PAGE, ...(pageParam ? { before: pageParam } : {}) },
          },
        }),
      ),
    getNextPageParam: (last) => last.next_before ?? undefined,
  });
}

/** 운영진 취소 (A44): 대기는 항상 해제, 승인된 신청만 환불 선택 */
export function useStaffCancel(cohortId: string, teamId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (v: { requestId: string; reason: string; refund: boolean }) =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/mentoring/requests/{request_id}/cancel", {
          params: { path: { cohort_id: cohortId, request_id: v.requestId } },
          body: { reason: v.reason, refund: v.refund },
        }),
      ),
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: activityKeys.requests(cohortId, teamId) }),
        client.invalidateQueries({ queryKey: activityKeys.sessions(cohortId, teamId) }),
        client.invalidateQueries({ queryKey: ["admin-mentoring", "session", cohortId] }),
        client.invalidateQueries({ queryKey: teamKeys.list(cohortId) }),
        client.invalidateQueries({ queryKey: ["admin-mentoring", "ledger", cohortId] }),
      ]),
  });
}
