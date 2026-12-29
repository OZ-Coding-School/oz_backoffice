import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

import { attendanceKeys } from "./api";

export type StudentMonth = components["schemas"]["StudentAttendanceMonthResponse"];
export type StudentHeader = StudentMonth["student"];
export type MonthDay = components["schemas"]["MonthDayResponse"];
export type StudentDay = components["schemas"]["StudentAttendanceDayResponse"];
export type DayBreak = components["schemas"]["DayBreakResponse"];
export type DayVacation = components["schemas"]["DayVacationResponse"];
export type VacationPeriod = components["schemas"]["VacationPeriodResponse"];
export type DaySegment = components["schemas"]["DaySegmentResponse"];
export type History = components["schemas"]["HistoryResponse"];
export type HistoryType = History["type"];
export type WarningDecision = NonNullable<DayBreak["warning_decision"]>;
export type BreakEndReason = NonNullable<DayBreak["end_reason"]>;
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
    void client.invalidateQueries({ queryKey: ["admin-attendance", "live", cohortId] });
  };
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

export type DayNote = StudentDay["notes"][number];
export type WarningBody = components["schemas"]["WarningDecisionRequest"];

/** 1회 휴식 초과 경고 결정: 제재 없음(사유 필수)·경고 처리(사유 자동), 그날 안에 한 번만 (R-3b, T88) */
export function useDecideWarning(cohortId: string, studentId: string) {
  const invalidate = useInvalidateStudent(cohortId, studentId);
  return useMutation({
    mutationFn: ({ breakId, body }: { breakId: string; body: WarningBody }) =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/attendance/breaks/{break_id}/warning", {
          params: { path: { cohort_id: cohortId, break_id: breakId } },
          body,
        }),
      ),
    onSuccess: invalidate,
  });
}

/** 날짜 메모 쓰기·고치기·지우기 (수강생 × 날짜, 1,000자, 내 메모만 고치고 지움, R-5b) */
export function useDayNotes(cohortId: string, studentId: string, day: string) {
  const invalidate = useInvalidateStudent(cohortId, studentId);
  const path = { cohort_id: cohortId, student_id: studentId, day };
  const create = useMutation({
    mutationFn: (body: string) =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/attendance/students/{student_id}/days/{day}/notes", {
          params: { path },
          body: { body },
        }),
      ),
    onSuccess: invalidate,
  });
  const update = useMutation({
    mutationFn: ({ noteId, body }: { noteId: string; body: string }) =>
      unwrap(
        api.PATCH("/api/v1/admin/cohorts/{cohort_id}/attendance/students/{student_id}/days/{day}/notes/{note_id}", {
          params: { path: { ...path, note_id: noteId } },
          body: { body },
        }),
      ),
    onSuccess: invalidate,
  });
  const remove = useMutation({
    mutationFn: (noteId: string) =>
      unwrap(
        api.DELETE("/api/v1/admin/cohorts/{cohort_id}/attendance/students/{student_id}/days/{day}/notes/{note_id}", {
          params: { path: { ...path, note_id: noteId } },
        }),
      ),
    onSuccess: invalidate,
  });
  return { create, update, remove };
}
