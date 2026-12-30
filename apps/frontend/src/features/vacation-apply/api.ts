import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

export type VacationSummary = components["schemas"]["VacationSummaryResponse"];
export type VacationFormValues = components["schemas"]["VacationFormResponse"];
export type VacationRequest = components["schemas"]["VacationRequestResponse"];
export type VacationCheck = components["schemas"]["VacationCheckResponse"];
export type SelectableState = components["schemas"]["SelectableState"];

export const vacationKeys = {
  all: ["my-vacations"] as const,
  summary: (cohortId: string) => ["my-vacations", "summary", cohortId] as const,
  form: (cohortId: string) => ["my-vacations", "form", cohortId] as const,
  request: (id: string) => ["my-vacations", "request", id] as const,
};

/** 내 휴가 현황 (VA-2, V20 ②): 단위기간·사용·미사용·다음 지급일·고를 수 있는 날 */
export const vacationSummaryQuery = (cohortId: string) =>
  queryOptions({
    queryKey: vacationKeys.summary(cohortId),
    queryFn: () => unwrap(api.GET("/api/v1/me/vacations/summary", { params: { query: { cohort_id: cohortId } } })),
    enabled: !!cohortId,
  });

/** 휴가신청서 미리보기 값 (V20 ①) */
export const vacationFormQuery = (cohortId: string) =>
  queryOptions({
    queryKey: vacationKeys.form(cohortId),
    queryFn: () => unwrap(api.GET("/api/v1/me/vacations/form", { params: { query: { cohort_id: cohortId } } })),
    enabled: !!cohortId,
    staleTime: 5 * 60_000,
  });

export const vacationRequestQuery = (id: string) =>
  queryOptions({
    queryKey: vacationKeys.request(id),
    queryFn: () => unwrap(api.GET("/api/v1/me/vacations/{request_id}", { params: { path: { request_id: id } } })),
  });

/** 기간 미리 확인 (V20 ③): 저장 없이 신청과 같은 규칙으로 검사 */
export function useCheckVacation() {
  return useMutation({
    mutationFn: (body: { cohortId: string; start: string; end: string }) =>
      unwrap(
        api.POST("/api/v1/me/vacations/check", {
          body: { cohort_id: body.cohortId, start_date: body.start, end_date: body.end },
        }),
      ),
  });
}

export interface SubmitVacation {
  cohortId: string;
  start: string;
  end: string;
  reason: string;
  signature: Blob;
}

/** 신청 (multipart: 기간·사유·서명 PNG). 성공하면 현황을 다시 불러온다 */
export function useSubmitVacation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: SubmitVacation) =>
      unwrap(
        api.POST("/api/v1/me/vacations", {
          body: {
            cohort_id: input.cohortId,
            start_date: input.start,
            end_date: input.end,
            ...(input.reason ? { reason: input.reason } : {}),
            // 생성 타입은 파일을 문자열(binary)로 적는다. 실제로는 Blob을 FormData로 보낸다 (외부 경계)
            signature: input.signature as unknown as string,
          },
          bodySerializer: (body) => {
            const form = new FormData();
            form.append("cohort_id", body.cohort_id);
            form.append("start_date", body.start_date);
            form.append("end_date", body.end_date);
            if (body.reason) form.append("reason", body.reason);
            form.append("signature", input.signature, "signature.png");
            return form;
          },
        }),
      ),
    onSuccess: (created) => {
      queryClient.setQueryData(vacationKeys.request(created.id), created);
      void queryClient.invalidateQueries({ queryKey: vacationKeys.summary(created.cohort_id) });
    },
  });
}
