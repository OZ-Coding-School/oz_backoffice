import { useInfiniteQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ChevronRight, Search, Send } from "lucide-react";
import { useEffect, useState } from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { LoadMore } from "@/components/load-more";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { formatKst } from "@/lib/datetime";
import { UNDERLINE_TAB_LIST, underlineTabClass } from "@/lib/underline-tab";
import { useDebounced } from "@/lib/use-debounced";
import { cn } from "@/lib/utils";

import { DELIVERY_STATUS, isSinglePerson, noticeBadge, peopleText } from "../deliveries";
import { deliveriesQuery, type Delivery, type DeliveryFilter, type DeliveryTab } from "../delivery-api";
import { DeliverySheet } from "./delivery-sheet";

export interface DeliveriesSearch {
  tab?: "dm";
  status?: DeliveryFilter;
  q?: string;
  /** 발송 패널 */
  delivery?: string;
}

const FILTERS: { value: DeliveryFilter | undefined; label: string; key: "all" | "sent" | "failed" | "cancelled" }[] = [
  { value: undefined, label: "전체", key: "all" },
  { value: "sent", label: "전송 완료", key: "sent" },
  { value: "failed", label: "전송 실패", key: "failed" },
  { value: "cancelled", label: "취소됨", key: "cancelled" },
];

const COLS = ["w-28", "w-40", "w-32", "", "w-28", "w-20", "w-10"];

/** 출결 › 발송 이력 (FA-6, T97): Slack 알림 · 수강생 DM 탭, 상태 거르기·검색, 행 → 발송 패널 */
export function DeliveriesPage({ cohortId, search }: { cohortId: string; search: DeliveriesSearch }) {
  const navigate = useNavigate();
  const tab: DeliveryTab = search.tab ?? "slack";
  const list = useInfiniteQuery(deliveriesQuery(cohortId, tab, search.status, search.q ?? ""));
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const first = list.data?.pages[0];
  const [q, setQ] = useState(search.q ?? "");
  const debounced = useDebounced(q.trim());

  // 검색어는 입력이 멈추면 주소에 반영한다
  useEffect(() => {
    if ((search.q ?? "") === debounced) return;
    void navigate({
      to: "/admin/attendance/deliveries",
      search: { ...search, cohort: cohortId, delivery: undefined, q: debounced || undefined },
      replace: true,
    });
  }, [debounced, search, navigate, cohortId]);

  const tabs: { value: DeliveryTab; label: string; n: number | undefined }[] = [
    { value: "slack", label: "Slack 알림", n: first?.tab_counts.slack },
    { value: "dm", label: "수강생 DM", n: first?.tab_counts.dm },
  ];
  const people = tab === "slack" ? "해당 인원" : "대상";

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        icon={Send}
        title="발송 이력"
        description="출결 Slack 알림과 수강생 Discord DM을 보낸 기록이에요. 실패·확인 필요는 행을 눌러 확인 처리해요."
      />
      <nav aria-label="발송 종류">
        <ul className={UNDERLINE_TAB_LIST}>
          {tabs.map((t) => (
            <li key={t.value}>
              <Link
                to="/admin/attendance/deliveries"
                search={{
                  cohort: cohortId,
                  q: search.q,
                  tab: t.value === "dm" ? "dm" : undefined,
                }}
                aria-current={t.value === tab ? "page" : undefined}
                aria-label={t.n === undefined ? t.label : `${t.label} ${t.n}`}
                className={underlineTabClass(t.value === tab)}
              >
                {t.label}
                {t.n === undefined ? null : <span>{t.n}</span>}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <section aria-label="발송" className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm">
        <div className="flex items-center gap-2 p-4">
          <nav aria-label="발송 상태">
            <ul className="flex gap-1">
              {FILTERS.map((f) => {
                const active = f.value === search.status;
                const n = first?.counts[f.key];
                return (
                  <li key={f.key}>
                    <Link
                      to="/admin/attendance/deliveries"
                      search={{ ...search, cohort: cohortId, delivery: undefined, status: f.value }}
                      aria-current={active ? "page" : undefined}
                      aria-label={n === undefined ? f.label : `${f.label} ${n}`}
                      className={cn(
                        "inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-body-sm outline-none focus-visible:ring-2 focus-visible:ring-ring",
                        active
                          ? "bg-accent font-semibold text-primary-text"
                          : "text-muted-foreground hover:bg-muted hover:text-foreground",
                      )}
                    >
                      {f.label}
                      {n === undefined ? null : <span className="font-normal">{n}</span>}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </nav>
          <span className="flex-1" />
          <div className="relative w-55">
            <Search aria-hidden className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              aria-label="발송 검색"
              placeholder="이름·문구 검색"
              value={q}
              maxLength={100}
              onChange={(e) => setQ(e.target.value)}
              className="pl-9"
            />
          </div>
        </div>
        {list.isPending ? (
          <div className="flex justify-center border-t border-border py-10">
            <Spinner />
          </div>
        ) : list.isError ? (
          <div className="border-t border-border">
            <ErrorState onRetry={() => void list.refetch()} />
          </div>
        ) : items.length === 0 ? (
          <div className="border-t border-border">
            <EmptyState
              icon={Send}
              title={
                search.q || search.status
                  ? "조건에 맞는 발송이 없어요"
                  : tab === "slack"
                    ? "보낸 Slack 알림이 없어요"
                    : "보낸 수강생 DM이 없어요"
              }
            />
          </div>
        ) : (
          <>
            <table className="w-full table-fixed border-t border-border">
              <colgroup>
                {COLS.map((c, i) => (
                  <col key={i} className={c} />
                ))}
              </colgroup>
              <thead className="bg-muted">
                <tr>
                  {["보낸 시각", "종류", people, "내용", "상태", "재시도"].map((h) => (
                    <th
                      key={h}
                      scope="col"
                      className="px-3 py-2.5 text-left text-caption font-normal whitespace-nowrap text-muted-foreground first:pl-4"
                    >
                      {h}
                    </th>
                  ))}
                  <th scope="col">
                    <span className="sr-only">열기</span>
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {items.map((d) => (
                  <DeliveryRow
                    key={d.id}
                    d={d}
                    open={d.id === search.delivery}
                    onOpen={() =>
                      void navigate({
                        to: "/admin/attendance/deliveries",
                        search: { ...search, cohort: cohortId, delivery: d.id },
                      })
                    }
                  />
                ))}
              </tbody>
            </table>
            {list.hasNextPage ? (
              <LoadMore
                loading={list.isFetchingNextPage}
                label="더 불러오는 중…"
                onVisible={() => void list.fetchNextPage()}
              />
            ) : null}
          </>
        )}
        <div className="flex items-center gap-3 border-t border-border px-4 py-2.5 text-caption text-muted-foreground">
          <span className="flex-1">
            {first ? `${first.counts[FILTERS.find((f) => f.value === search.status)?.key ?? "all"]}건 · ` : ""}
            행을 누르면 보낸 문구·상태 이력이 열려요
          </span>
          <span>전송 실패 = 전송 실패·확인 필요 · 전송 대기·전송중 발송은 상태가 정해지면 보여요</span>
        </div>
      </section>
      <DeliverySheet
        cohortId={cohortId}
        deliveryId={search.delivery}
        onClose={() =>
          void navigate({
            to: "/admin/attendance/deliveries",
            search: { ...search, cohort: cohortId, delivery: undefined },
            replace: true,
          })
        }
      />
    </div>
  );
}

function DeliveryRow({ d, open, onOpen }: { d: Delivery; open: boolean; onOpen: () => void }) {
  const at = d.sent_at ?? d.created_at;
  const notice = noticeBadge(d);
  const status = DELIVERY_STATUS[d.status];
  const single = isSinglePerson(d);
  const trouble = d.status === "FAILED" || d.status === "UNCERTAIN";
  return (
    <tr
      className={cn(
        "relative cursor-pointer hover:bg-muted/60",
        trouble && "bg-destructive-subtle/60",
        open && "bg-accent/60",
      )}
    >
      <td className="py-3 pr-3 pl-4">
        <button
          type="button"
          aria-label={`${notice.label} ${formatKst(at, "M월 d일 HH:mm")} 발송 열기`}
          onClick={onOpen}
          className="flex items-baseline gap-2 text-left outline-none after:absolute after:inset-0 focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset"
        >
          <span className="text-body-strong text-foreground tabular-nums">{formatKst(at, "HH:mm")}</span>
          <span className="text-caption text-muted-foreground tabular-nums">{formatKst(at, "M/d")}</span>
        </button>
      </td>
      <td className="px-3 py-3">
        <Badge variant={notice.variant}>{notice.label}</Badge>
      </td>
      <td
        className={cn(
          "truncate px-3 py-3 text-body",
          single ? "font-semibold text-foreground" : "text-muted-foreground",
        )}
      >
        {peopleText(d.people)}
      </td>
      <td className="px-3 py-3 text-body-sm text-foreground">
        <span className="line-clamp-2">{d.preview}</span>
      </td>
      <td className="px-3 py-3">
        <Badge variant={status.variant}>{status.label}</Badge>
      </td>
      <td className="px-3 py-3 text-body-sm tabular-nums">
        {d.manual_retries > 0 ? (
          <span className="text-foreground">
            {d.manual_retries} / {d.max_manual_retries}
          </span>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </td>
      <td className="py-3 pr-4 text-muted-foreground">
        <ChevronRight aria-hidden className="size-4" />
      </td>
    </tr>
  );
}
