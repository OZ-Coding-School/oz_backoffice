import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

import { attendanceKeys } from "./api";

export type StudentMonth = components["schemas"]["StudentAttendanceMonthResponse"];
export type StudentHeader = StudentMonth["student"];
export type MonthDay = components["schemas"]["MonthDayResponse"];
export type StudentDay = components["schemas"]["StudentAttendanceDayResponse"];
export type DayBreak = components["schemas"]["DayBreakResponse"];
export type DaySegment = components["schemas"]["DaySegmentResponse"];
export type History = components["schemas"]["HistoryResponse"];
export type HistoryDetail = components["schemas"]["HistoryDetailResponse"];
export type HistoryType = History["type"];
export type CheckResult = NonNullable<History["check_result"]>;
export type CheckAction = components["schemas"]["HistoryCheckRequest"]["action"];
export type Correction = components["schemas"]["CorrectionResponse"];
export type CorrectionDetail = components["schemas"]["CorrectionDetailResponse"];
export type CorrectionStatus = Correction["status"];
export type CorrectionCode = components["schemas"]["CorrectionCreateRequest"]["requested_codes"][number];
export type CorrectionCreateBody = components["schemas"]["CorrectionCreateRequest"];
export type CorrectionUpdateBody = components["schemas"]["CorrectionUpdateRequest"];
export type RosterLinkBody = components["schemas"]["AttendanceRosterLinkFields"];
export type DiscordMember = components["schemas"]["AttendanceDiscordMemberResponse"];

export const studentKeys = {
  all: (cohortId: string, studentId: string) => ["admin-attendance", "student", cohortId, studentId] as const,
  month: (cohortId: string, studentId: string, month: string) =>
    ["admin-attendance", "student", cohortId, studentId, "month", month] as const,
  day: (cohortId: string, studentId: string, day: string) =>
    ["admin-attendance", "student", cohortId, studentId, "day", day] as const,
  histories: (cohortId: string, studentId: string, day: string) =>
    ["admin-attendance", "student", cohortId, studentId, "histories", day] as const,
  history: (cohortId: string, historyId: string) => ["admin-attendance", "history", cohortId, historyId] as const,
  corrections: (cohortId: string, studentId: string, day: string) =>
    ["admin-attendance", "student", cohortId, studentId, "corrections", day] as const,
  correction: (cohortId: string, correctionId: string) =>
    ["admin-attendance", "correction", cohortId, correctionId] as const,
  discordMembers: (cohortId: string) => ["admin-attendance", "discord-members", cohortId] as const,
};

/** 수강생 출결 상세 (월): 연결 정보·달력·요약·보는 사람이 할 수 있는 일 (AT-14d). 월이 없으면 이번 달 */
export function studentMonthQuery(cohortId: string, studentId: string, month: string | undefined) {
  return queryOptions({
    queryKey: studentKeys.month(cohortId, studentId, month ?? "current"),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/attendance/students/{student_id}", {
          params: { path: { cohort_id: cohortId, student_id: studentId }, query: month ? { month } : {} },
        }),
      ),
  });
}

/** 수강생 출결 상세 (하루): 기준 시각·HRD·ZEP·휴식·하루 흐름·휴식 기록 */
export function studentDayQuery(cohortId: string, studentId: string, day: string) {
  return queryOptions({
    queryKey: studentKeys.day(cohortId, studentId, day),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/attendance/students/{student_id}/days/{day}", {
          params: { path: { cohort_id: cohortId, student_id: studentId, day } },
        }),
      ),
  });
}

/** 그날 히스토리 (시각순, 하루는 100건 안) */
export function dayHistoriesQuery(cohortId: string, studentId: string, day: string) {
  return queryOptions({
    queryKey: studentKeys.histories(cohortId, studentId, day),
    queryFn: async () => {
      const page = await unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/attendance/histories", {
          params: {
            path: { cohort_id: cohortId },
            query: { student_id: studentId, from: day, to: day, limit: 100 },
          },
        }),
      );
      return [...page.items].reverse();
    },
  });
}

export function historyQuery(cohortId: string, historyId: string) {
  return queryOptions({
    queryKey: studentKeys.history(cohortId, historyId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/attendance/histories/{history_id}", {
          params: { path: { cohort_id: cohortId, history_id: historyId } },
        }),
      ),
  });
}

/** 그날 출결 정정 기록 */
export function dayCorrectionsQuery(cohortId: string, studentId: string, day: string) {
  return queryOptions({
    queryKey: studentKeys.corrections(cohortId, studentId, day),
    queryFn: async () => {
      const page = await unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/attendance/corrections", {
          params: {
            path: { cohort_id: cohortId },
            query: { student_id: studentId, from: day, to: day, limit: 100 },
          },
        }),
      );
      return page.items;
    },
  });
}

export function correctionQuery(cohortId: string, correctionId: string) {
  return queryOptions({
    queryKey: studentKeys.correction(cohortId, correctionId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/attendance/corrections/{correction_id}", {
          params: { path: { cohort_id: cohortId, correction_id: correctionId } },
        }),
      ),
  });
}

/** 기수 디스코드 서버 멤버 (연결된 수강생 함께, AT-4b). 서버가 없으면 오류 */
export function discordMembersQuery(cohortId: string) {
  return queryOptions({
    queryKey: studentKeys.discordMembers(cohortId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/attendance/discord/members", {
          params: { path: { cohort_id: cohortId } },
        }),
      ),
    staleTime: 60_000,
    retry: false,
  });
}

function useInvalidateStudent(cohortId: string, studentId: string) {
  const client = useQueryClient();
  return () => {
    void client.invalidateQueries({ queryKey: studentKeys.all(cohortId, studentId) });
    void client.invalidateQueries({ queryKey: ["admin-attendance", "history", cohortId] });
    void client.invalidateQueries({ queryKey: ["admin-attendance", "correction", cohortId] });
    void client.invalidateQueries({ queryKey: ["admin-attendance", "live", cohortId] });
  };
}

/** 히스토리 처리: 조치 없음 · 휴식으로 처리(+ 경고 1회) · 경고 취소 (T70) */
export function useCheckHistory(cohortId: string, studentId: string) {
  const invalidate = useInvalidateStudent(cohortId, studentId);
  return useMutation({
    mutationFn: ({ historyId, ...body }: { historyId: string; action: CheckAction; warning: boolean; memo: string }) =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/attendance/histories/{history_id}/check", {
          params: { path: { cohort_id: cohortId, history_id: historyId } },
          body,
        }),
      ),
    onSuccess: invalidate,
  });
}

/** 출결 정정 완료: 정정 기록 만들기 (과정 운영매니저만, T70 ③④) */
export function useCreateCorrection(cohortId: string, studentId: string) {
  const invalidate = useInvalidateStudent(cohortId, studentId);
  return useMutation({
    mutationFn: (body: CorrectionCreateBody) =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/attendance/corrections", {
          params: { path: { cohort_id: cohortId } },
          body,
        }),
      ),
    onSuccess: invalidate,
  });
}

/** 정정 기록 고치기 (반영 대기만 내용, 반영됨·미반영은 메모만) */
export function useUpdateCorrection(cohortId: string, studentId: string) {
  const invalidate = useInvalidateStudent(cohortId, studentId);
  return useMutation({
    mutationFn: ({ correctionId, ...body }: CorrectionUpdateBody & { correctionId: string }) =>
      unwrap(
        api.PATCH("/api/v1/admin/cohorts/{cohort_id}/attendance/corrections/{correction_id}", {
          params: { path: { cohort_id: cohortId, correction_id: correctionId } },
          body,
        }),
      ),
    onSuccess: invalidate,
  });
}

/** 외부 연동 정보 저장: ZEP 닉네임·Discord·일시 감시 제외 (AT-4a) */
export function useSaveRosterLink(cohortId: string, studentId: string) {
  const invalidate = useInvalidateStudent(cohortId, studentId);
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: RosterLinkBody) =>
      unwrap(
        api.PUT("/api/v1/admin/cohorts/{cohort_id}/attendance/roster/{student_id}", {
          params: { path: { cohort_id: cohortId, student_id: studentId } },
          body,
        }),
      ),
    onSuccess: () => {
      invalidate();
      void client.invalidateQueries({ queryKey: studentKeys.discordMembers(cohortId) });
      void client.invalidateQueries({ queryKey: attendanceKeys.all });
    },
  });
}
