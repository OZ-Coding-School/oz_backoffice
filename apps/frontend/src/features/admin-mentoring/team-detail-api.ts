import { infiniteQueryOptions, queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

import { teamKeys } from "./teams-api";

export type TeamTransaction = components["schemas"]["TransactionResponse"];
export type TeamUpdateBody = components["schemas"]["TeamUpdate"];

export const LEDGER_PAGE = 20;

export const teamDetailKeys = {
  detail: (cohortId: string, teamId: string) => [...teamKeys.list(cohortId), teamId] as const,
  ledger: (cohortId: string, accountId: string) => ["admin-mentoring", "ledger", cohortId, accountId] as const,
};

/** 팀 상세 머리 (A116): 목록 항목과 같은 응답 */
export function teamQuery(cohortId: string, teamId: string) {
  return queryOptions({
    queryKey: teamDetailKeys.detail(cohortId, teamId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring-teams/{team_id}", {
          params: { path: { cohort_id: cohortId, team_id: teamId } },
        }),
      ),
  });
}

/** 팀 계좌 원장 (최신순, 20개씩, 커서 before = 마지막 원장 ID) */
export function teamLedgerQuery(cohortId: string, accountId: string) {
  return infiniteQueryOptions({
    queryKey: teamDetailKeys.ledger(cohortId, accountId),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring-balances/{account_id}/transactions", {
          params: {
            path: { cohort_id: cohortId, account_id: accountId },
            query: { limit: LEDGER_PAGE, ...(pageParam ? { before: pageParam } : {}) },
          },
        }),
      ),
    getNextPageParam: (last) => (last.length < LEDGER_PAGE ? undefined : (last.at(-1)?.id ?? undefined)),
  });
}

/** 팀이 바뀌면 그 기수 팀 목록·이 팀·팀 없는 수강생을 함께 다시 불러온다 (상세 키는 목록 키 아래) */
function useTeamInvalidate(cohortId: string) {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: teamKeys.list(cohortId) });
}

export function useUpdateTeam(cohortId: string, teamId: string) {
  const invalidate = useTeamInvalidate(cohortId);
  return useMutation({
    mutationFn: (body: TeamUpdateBody) =>
      unwrap(
        api.PATCH("/api/v1/admin/cohorts/{cohort_id}/mentoring-teams/{team_id}", {
          params: { path: { cohort_id: cohortId, team_id: teamId } },
          body,
        }),
      ),
    onSuccess: invalidate,
  });
}

export function useDeleteTeam(cohortId: string, teamId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.DELETE("/api/v1/admin/cohorts/{cohort_id}/mentoring-teams/{team_id}", {
          params: { path: { cohort_id: cohortId, team_id: teamId } },
        }),
      ),
    onSuccess: () => {
      // 지운 팀의 상세는 다시 부르지 않는다 (404)
      client.removeQueries({ queryKey: teamDetailKeys.detail(cohortId, teamId) });
      return client.invalidateQueries({ queryKey: teamKeys.list(cohortId) });
    },
  });
}

export function useAddMember(cohortId: string, teamId: string) {
  const invalidate = useTeamInvalidate(cohortId);
  return useMutation({
    mutationFn: (studentId: string) =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/mentoring-teams/{team_id}/members", {
          params: { path: { cohort_id: cohortId, team_id: teamId } },
          body: { student_id: studentId },
        }),
      ),
    onSuccess: invalidate,
  });
}

export function useRemoveMember(cohortId: string, teamId: string) {
  const invalidate = useTeamInvalidate(cohortId);
  return useMutation({
    mutationFn: (studentId: string) =>
      unwrap(
        api.DELETE("/api/v1/admin/cohorts/{cohort_id}/mentoring-teams/{team_id}/members/{student_id}", {
          params: { path: { cohort_id: cohortId, team_id: teamId, student_id: studentId } },
        }),
      ),
    onSuccess: invalidate,
  });
}

export interface AdjustInput {
  /** 60분 단위, 지급은 +, 차감은 − */
  minutes: number;
  reason: string;
  /** 같은 조정을 두 번 보내지 않도록 창을 열 때 정한다 */
  idempotencyKey: string;
}

/** 팀 계좌 지급·차감 조정 (A40) */
export function useAdjustAccount(cohortId: string, accountId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (v: AdjustInput) =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/mentoring-balances/{account_id}/adjustments", {
          params: {
            path: { cohort_id: cohortId, account_id: accountId },
            header: { "Idempotency-Key": v.idempotencyKey },
          },
          body: { minutes: v.minutes, reason: v.reason },
        }),
      ),
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: teamKeys.list(cohortId) }),
        client.invalidateQueries({ queryKey: teamDetailKeys.ledger(cohortId, accountId) }),
      ]),
  });
}

/** 팀 계좌 사용 기간 수정 (기수 기간 안, A40) */
export function useChangeValidity(cohortId: string, accountId: string) {
  const invalidate = useTeamInvalidate(cohortId);
  return useMutation({
    mutationFn: (v: { validFrom: string; validUntil: string }) =>
      unwrap(
        api.PATCH("/api/v1/admin/cohorts/{cohort_id}/mentoring-balances/{account_id}", {
          params: { path: { cohort_id: cohortId, account_id: accountId } },
          body: { valid_from: v.validFrom, valid_until: v.validUntil },
        }),
      ),
    onSuccess: invalidate,
  });
}
