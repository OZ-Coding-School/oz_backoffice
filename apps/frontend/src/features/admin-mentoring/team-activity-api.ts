import { infiniteQueryOptions, queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

export type AdminRequest = components["schemas"]["AdminRequestResponse"];
export type AdminSession = components["schemas"]["AdminSessionResponse"];
export type AdminThread = components["schemas"]["AdminThreadResponse"];
export type AdminMessage = components["schemas"]["MessageResponse"];
export type SessionArtifact = components["schemas"]["ArtifactResponse"];

export const ACTIVITY_PAGE = 20;

/** 예약·채팅의 주인: 팀(그 팀 예약) 또는 수강 등록(그 수강생의 1:1 예약, A59) */
export interface ReservationOwner {
  kind: "team" | "student";
  id: string;
}

function ownerQuery(owner: ReservationOwner) {
  return owner.kind === "team" ? { team_id: owner.id } : { student_id: owner.id };
}
const MESSAGE_PAGE = 50;

export const activityKeys = {
  requests: (cohortId: string, owner: ReservationOwner) =>
    ["admin-mentoring", "owner-requests", cohortId, owner.kind, owner.id] as const,
  request: (cohortId: string, requestId: string) => ["admin-mentoring", "request", cohortId, requestId] as const,
  session: (cohortId: string, sessionId: string) => ["admin-mentoring", "session", cohortId, sessionId] as const,
  note: (cohortId: string, sessionId: string) => ["admin-mentoring", "session", cohortId, sessionId, "note"] as const,
  artifacts: (cohortId: string, sessionId: string) =>
    ["admin-mentoring", "session", cohortId, sessionId, "artifacts"] as const,
  threads: (cohortId: string, owner: ReservationOwner) =>
    ["admin-mentoring", "owner-threads", cohortId, owner.kind, owner.id] as const,
  messages: (cohortId: string, threadId: string) => ["admin-mentoring", "messages", cohortId, threadId] as const,
};

/** 팀·수강생의 예약 (최신 신청 순, 20개씩, offset) */
export function ownerRequestsQuery(cohortId: string, owner: ReservationOwner) {
  return infiniteQueryOptions({
    queryKey: activityKeys.requests(cohortId, owner),
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/requests", {
          params: {
            path: { cohort_id: cohortId },
            query: { ...ownerQuery(owner), limit: ACTIVITY_PAGE, offset: pageParam },
          },
        }),
      ),
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + last.limit : undefined),
  });
}

/** 예약 단건 (A127): 다른 메뉴에서 예약 패널을 제자리로 열 때 (F110) */
export function requestQuery(cohortId: string, requestId: string) {
  return queryOptions({
    queryKey: activityKeys.request(cohortId, requestId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/requests/{request_id}", {
          params: { path: { cohort_id: cohortId, request_id: requestId } },
        }),
      ),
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

/** 팀·수강생의 채팅방 (운영진 열람, A57) */
export function ownerThreadsQuery(cohortId: string, owner: ReservationOwner) {
  return queryOptions({
    queryKey: activityKeys.threads(cohortId, owner),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/chat/threads", {
          params: { path: { cohort_id: cohortId }, query: { ...ownerQuery(owner), limit: 20 } },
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

/** 운영진 취소 (A44): 대기는 항상 해제, 확정된 예약만 환불 선택. 예약·세션·팀·계좌를 모두 다시 불러온다 */
export function useStaffCancel(cohortId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (v: { requestId: string; reason: string; refund: boolean }) =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/mentoring/requests/{request_id}/cancel", {
          params: { path: { cohort_id: cohortId, request_id: v.requestId } },
          body: { reason: v.reason, refund: v.refund },
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: ["admin-mentoring"] }),
  });
}

/** 예약 관리 탭 (F102-2): 전체 · 승인 대기 · 확정 · 반려·취소 · 기록 미제출 */
export type ReservationTab = "all" | "pending" | "approved" | "closed" | "unrecorded";

export interface ReservationFilter {
  tab: ReservationTab;
  q?: string;
  mentorId?: string;
  kind?: "one" | "team";
}

const TAB_STATUSES: Record<Exclude<ReservationTab, "unrecorded">, AdminRequest["status"][]> = {
  all: [],
  pending: ["PENDING"],
  approved: ["APPROVED"],
  closed: ["REJECTED", "CANCELED"],
};

/** 기수 전체 예약 (A118): 탭·검색·멘토·종류, 20개씩 offset. 응답 counts는 탭 건수 */
export function cohortReservationsQuery(cohortId: string, f: ReservationFilter) {
  return infiniteQueryOptions({
    queryKey: ["admin-mentoring", "reservations", cohortId, f.tab, f.q ?? "", f.mentorId ?? "", f.kind ?? ""] as const,
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/requests", {
          params: {
            path: { cohort_id: cohortId },
            query: {
              limit: ACTIVITY_PAGE,
              offset: pageParam,
              ...(f.tab === "unrecorded" ? { view: "unrecorded" as const } : {}),
              ...(f.tab !== "unrecorded" && TAB_STATUSES[f.tab].length ? { status: TAB_STATUSES[f.tab] } : {}),
              ...(f.q ? { q: f.q } : {}),
              ...(f.mentorId ? { mentor_id: f.mentorId } : {}),
              ...(f.kind ? { kind: f.kind } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + last.limit : undefined),
  });
}
