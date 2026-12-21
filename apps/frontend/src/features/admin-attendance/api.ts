import { infiniteQueryOptions, queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

export type AttendanceSettings = components["schemas"]["AttendanceSettingsResponse"];
export type AttendanceSettingsBody = components["schemas"]["AttendanceSettingsUpdateRequest"];
export type AttendanceSettingsFields = components["schemas"]["AttendanceSettingsFields"];
export type DayGuide = components["schemas"]["AttendanceDayGuideResponse"];
export type SlackChannel = components["schemas"]["AttendanceChannelResponse"];
export type SetupCheck = components["schemas"]["AttendanceSetupCheckResponse"];
export type AttendanceChange = components["schemas"]["AttendanceChangeResponse"];
export type DmTemplate = components["schemas"]["AttendanceDiscordTestRequest"]["template"];

export const attendanceKeys = {
  all: ["admin-attendance"] as const,
  settings: (cohortId: string) => ["admin-attendance", "settings", cohortId] as const,
  preview: (cohortId: string, fields: AttendanceSettingsFields) =>
    ["admin-attendance", "preview", cohortId, fields] as const,
  changes: (cohortId: string) => ["admin-attendance", "changes", cohortId] as const,
  setupCheck: (cohortId: string) => ["admin-attendance", "setup-check", cohortId] as const,
  slackChannels: () => ["admin-attendance", "slack-channels"] as const,
  bootcampChannels: () => ["admin-attendance", "bootcamp-channel"] as const,
  bootcampChannel: (bootcampId: string) => ["admin-attendance", "bootcamp-channel", bootcampId] as const,
};

/** 과정 알림 채널 id (학사 › 과정 패널에서 보기만, T19) */
export function bootcampChannelQuery(bootcampId: string) {
  return queryOptions({
    queryKey: attendanceKeys.bootcampChannel(bootcampId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/bootcamps/{bootcamp_id}/attendance/slack-channel", {
          params: { path: { bootcamp_id: bootcampId } },
        }),
      ),
  });
}

/** 기수 출결 설정 + 알림 담당·하루 기준 시각·추천 채널 이름 (T19·T65). 저장 전이면 기본값 */
export function attendanceSettingsQuery(cohortId: string) {
  return queryOptions({
    queryKey: attendanceKeys.settings(cohortId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/attendance/settings", {
          params: { path: { cohort_id: cohortId } },
        }),
      ),
  });
}

/** 저장하지 않고 고친 값으로 하루 기준 시각 (T65). 잘못된 값이면 422 */
export function dayGuidePreviewQuery(cohortId: string, fields: AttendanceSettingsFields) {
  return queryOptions({
    queryKey: attendanceKeys.preview(cohortId, fields),
    queryFn: () =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/attendance/settings/preview", {
          params: { path: { cohort_id: cohortId } },
          body: fields,
        }),
      ),
    staleTime: Infinity,
    retry: false,
  });
}

/** 저장된 설정 점검 (T29). 바꾸는 것은 없지만 Slack·Discord를 부르므로 열 때 한 번·[다시 점검] */
export function setupCheckQuery(cohortId: string) {
  return queryOptions({
    queryKey: attendanceKeys.setupCheck(cohortId),
    queryFn: () =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/attendance/setup-check", {
          params: { path: { cohort_id: cohortId } },
        }),
      ),
    staleTime: 5 * 60_000,
    retry: false,
  });
}

/** 봇이 볼 수 있는 Slack 채널 (화면은 봇이 들어간 채널만 쓴다, T65). Slack 연결이 없으면 503 */
export const slackChannelsQuery = queryOptions({
  queryKey: attendanceKeys.slackChannels(),
  queryFn: () => unwrap(api.GET("/api/v1/admin/attendance/slack/channels")),
  staleTime: 60_000,
  retry: false,
});

/** 설정 변경 이력 (T29, 최신순 50개씩) */
export function attendanceChangesQuery(cohortId: string) {
  return infiniteQueryOptions({
    queryKey: attendanceKeys.changes(cohortId),
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/attendance/changes", {
          params: { path: { cohort_id: cohortId }, query: pageParam ? { before: pageParam } : {} },
        }),
      ),
    initialPageParam: "",
    getNextPageParam: (last) => last.next_before ?? undefined,
  });
}

/** 설정 저장 (revision이 다르면 409 `attendance_settings_conflict`) */
export function useSaveAttendanceSettings(cohortId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: AttendanceSettingsBody) =>
      unwrap(
        api.PUT("/api/v1/admin/cohorts/{cohort_id}/attendance/settings", {
          params: { path: { cohort_id: cohortId } },
          body,
        }),
      ),
    onSuccess: (saved) => {
      client.setQueryData(attendanceKeys.settings(cohortId), saved);
      void client.invalidateQueries({ queryKey: attendanceKeys.changes(cohortId) });
      void client.invalidateQueries({ queryKey: attendanceKeys.setupCheck(cohortId) });
    },
  });
}

/** 과정 알림 채널 지정 (과정 공통, T19) */
export function useSaveBootcampChannel(cohortId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ bootcampId, channelId }: { bootcampId: string; channelId: string | null }) =>
      unwrap(
        api.PUT("/api/v1/admin/bootcamps/{bootcamp_id}/attendance/slack-channel", {
          params: { path: { bootcamp_id: bootcampId } },
          body: { slack_channel_id: channelId },
        }),
      ),
    onSuccess: () => invalidateAll(client, cohortId),
  });
}

/** 정해진 이름으로 비공개 채널을 만들어 바로 저장 (T27·T30). 채널이 비어 있을 때만 */
export function useCreateChannel(cohortId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (target: { kind: "zep"; revision: number } | { kind: "bootcamp"; bootcampId: string }) =>
      target.kind === "zep"
        ? unwrap(
            api.POST("/api/v1/admin/cohorts/{cohort_id}/attendance/zep-log-channel", {
              params: { path: { cohort_id: cohortId } },
              body: { revision: target.revision },
            }),
          )
        : unwrap(
            api.POST("/api/v1/admin/bootcamps/{bootcamp_id}/attendance/slack-channel", {
              params: { path: { bootcamp_id: target.bootcampId } },
            }),
          ),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: attendanceKeys.slackChannels() });
      invalidateAll(client, cohortId);
    },
  });
}

/** 시험 DM: 고른 문구를 예시 값으로 요청한 운영진 본인에게 (T31·T62 ⑥) */
export function useSendTestDm(cohortId: string) {
  return useMutation({
    mutationFn: (template: DmTemplate) =>
      unwrap(
        api.POST("/api/v1/admin/cohorts/{cohort_id}/attendance/discord/test", {
          params: { path: { cohort_id: cohortId } },
          body: { template },
        }),
      ),
  });
}

function invalidateAll(client: ReturnType<typeof useQueryClient>, cohortId: string) {
  void client.invalidateQueries({ queryKey: attendanceKeys.bootcampChannels() });
  void client.invalidateQueries({ queryKey: attendanceKeys.settings(cohortId) });
  void client.invalidateQueries({ queryKey: attendanceKeys.changes(cohortId) });
  void client.invalidateQueries({ queryKey: attendanceKeys.setupCheck(cohortId) });
}

export type AttendanceLive = components["schemas"]["AttendanceLiveResponse"];
export type LiveStudent = components["schemas"]["LiveStudentResponse"];
export type LiveStatus = LiveStudent["status"];
export type LivePhase = AttendanceLive["today"]["phase"];

/** 실시간 현황 (T69·F170): 오늘 일정·연동 경고·요약·수강생. 창이 보일 때 15초마다 다시 조회 */
export function attendanceLiveQuery(cohortId: string) {
  return queryOptions({
    queryKey: ["admin-attendance", "live", cohortId] as const,
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/attendance/live", {
          params: { path: { cohort_id: cohortId } },
        }),
      ),
    refetchInterval: 15_000,
  });
}
