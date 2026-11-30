import { infiniteQueryOptions } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema.gen";

export type ReservationViewCounts = components["schemas"]["ReservationViewCounts"];

export const PAGE_SIZE = 20;

/** 내 예약 탭 (F103·A119): 승인 대기 · 다가오는 · 지난 멘토링 · 취소·반려 (처음 열리는 탭은 다가오는) */
export const RESERVATION_TABS = [
  { value: "pending", label: "승인 대기" },
  { value: "upcoming", label: "다가오는" },
  { value: "past", label: "지난 멘토링" },
  { value: "closed", label: "취소·반려" },
] as const satisfies readonly { value: keyof ReservationViewCounts; label: string }[];

export type ReservationTab = (typeof RESERVATION_TABS)[number]["value"];

export function isReservationTab(value: unknown): value is ReservationTab {
  return RESERVATION_TABS.some((t) => t.value === value);
}

/** 예약 상세 탭 (F103): 신청 내용 · 세션 */
export type ReservationDetailTab = "request" | "session";

export const reservationKeys = {
  list: (tab: ReservationTab) => ["requests", "reservations", tab] as const,
};

/** 내 예약 (본인 1:1 + 소속 팀, 20개씩 이어 붙인다). 상세·취소는 신청 API를 그대로 쓴다 */
export function myReservationsQuery(tab: ReservationTab) {
  return infiniteQueryOptions({
    queryKey: reservationKeys.list(tab),
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/v1/me/mentoring/requests", {
          params: { query: { view: tab, limit: PAGE_SIZE, offset: pageParam } },
        }),
      ),
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + last.limit : undefined),
  });
}
