import { infiniteQueryOptions, queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

export type Mentee = components["schemas"]["MenteeResponse"];
export type EnrollmentStatus = components["schemas"]["EnrollmentStatus"];

export const MENTEE_PAGE = 50;

export const menteeKeys = {
  all: (cohortId: string) => ["admin-mentoring", "mentees", cohortId] as const,
  list: (cohortId: string, q: string, statuses: readonly EnrollmentStatus[]) =>
    [...menteeKeys.all(cohortId), "list", q, statuses.join(",")] as const,
  detail: (cohortId: string, studentId: string) => [...menteeKeys.all(cohortId), "detail", studentId] as const,
};

/** 1:1 멘토링 목록 (A59): 이름순, 50개씩 이어 붙인다 */
export function menteesQuery(cohortId: string, q: string, statuses: readonly EnrollmentStatus[]) {
  return infiniteQueryOptions({
    queryKey: menteeKeys.list(cohortId, q, statuses),
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/mentees", {
          params: {
            path: { cohort_id: cohortId },
            query: {
              limit: MENTEE_PAGE,
              offset: pageParam,
              ...(q ? { q } : {}),
              ...(statuses.length ? { status: [...statuses] } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + last.limit : undefined),
  });
}

/** 1:1 멘토링 상세 머리 (A117) */
export function menteeQuery(cohortId: string, studentId: string) {
  return queryOptions({
    queryKey: menteeKeys.detail(cohortId, studentId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/cohorts/{cohort_id}/mentoring/mentees/{student_id}", {
          params: { path: { cohort_id: cohortId, student_id: studentId } },
        }),
      ),
  });
}
