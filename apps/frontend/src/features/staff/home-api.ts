import { queryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

export type AdminHome = components["schemas"]["AdminHomeResponse"];
export type HomeMentoringTodo = components["schemas"]["HomeMentoringTodoResponse"];
export type HomeSettlementTodo = components["schemas"]["HomeSettlementTodoResponse"];

/** 운영진 홈 처리할 일 건수 (A124·F109). 권한 없는 섹션은 null */
export const adminHomeQuery = queryOptions({
  queryKey: ["admin-home"] as const,
  queryFn: () => unwrap(api.GET("/api/v1/admin/home")),
});

/** '2026-10' → '2026년 10월' */
export function monthLabel(month: string): string {
  const [year, m] = month.split("-");
  return `${year}년 ${Number(m)}월`;
}
