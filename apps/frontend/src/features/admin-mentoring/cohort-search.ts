import type { QueryClient } from "@tanstack/react-query";

import { staffAccessQuery } from "@/features/staff/api";
import { defaultCohort } from "@/features/staff/current-cohort";

/** 멘토링 화면의 기수: 주소 `?cohort=` (F108) */
export interface CohortSearch {
  cohort?: string;
}

export function cohortOf(search: Record<string, unknown>): CohortSearch {
  return typeof search.cohort === "string" && search.cohort ? { cohort: search.cohort } : {};
}

/** `?cohort=`가 없을 때 넣을 기수: 기억한 현재 기수 → 진행 중인 첫 기수 (F90·F108). 없으면 null */
export async function fallbackCohortId(queryClient: QueryClient): Promise<string | null> {
  const access = await queryClient.ensureQueryData(staffAccessQuery);
  return defaultCohort(access.cohorts)?.id ?? null;
}
