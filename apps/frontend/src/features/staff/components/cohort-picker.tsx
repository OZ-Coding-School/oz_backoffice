import { useQuery } from "@tanstack/react-query";
import { useNavigate, useRouterState } from "@tanstack/react-router";
import { BookOpen, Check, ChevronDown, ChevronRight, Clock, Search } from "lucide-react";
import { Popover as PopoverPrimitive } from "radix-ui";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Switch } from "@/components/ui/switch";
import type { CohortStatus } from "@/features/admin-academy/api";
import { COHORT_STATUS } from "@/features/admin-academy/labels";
import { cn } from "@/lib/utils";

import { rememberDashboardScope } from "@/features/admin-discord/dashboard";

import { staffAccessQuery, type StaffCohort } from "../api";
import {
  cohortIdOf,
  cohortSwitchPath,
  pickableCohorts,
  pushRecentCohort,
  recentCohortIds,
  rememberAdminScope,
  rememberSettlementCohort,
  rememberCohort,
} from "../current-cohort";

/** 기본으로 보이는 상태: 진행 중·개강 전 (종료·비활성은 '종료된 기수도 보기') */
const OPEN: readonly string[] = ["ONGOING", "PLANNED"];

const nameOf = (c: StaffCohort) => `${c.bootcamp_name} ${c.cohort_number}기`;
const dot = (d: string) => d.replaceAll("-", ".").slice(2);

/** 과정 목록 (서버 순서 = 진행 중 먼저를 지킨다) */
function bootcampsOf(cohorts: StaffCohort[]): { id: string; name: string; cohorts: StaffCohort[] }[] {
  const groups = new Map<string, { id: string; name: string; cohorts: StaffCohort[] }>();
  for (const c of cohorts) {
    const g = groups.get(c.bootcamp_id) ?? { id: c.bootcamp_id, name: c.bootcamp_name, cohorts: [] };
    g.cohorts.push(c);
    groups.set(c.bootcamp_id, g);
  }
  return [...groups.values()];
}

/**
 * 두 칸 기수 선택기 (F94): 왼쪽 과정 · 오른쪽 그 과정의 기수, 위에 검색과 최근 고른 기수.
 * 기본은 진행 중·개강 전만, '종료된 기수도 보기'로 나머지도.
 * `bar`는 상단 막대 모양, `field`는 화면 안 필터 모양. `allLabel`이 있으면 맨 위에 '전체' 항목(값 없음).
 * `onPickBootcamp`가 있으면 기수 목록 맨 위에 '과정 전체' 줄을 둔다(F96, `bootcampValue`가 그 선택).
 * `remember`가 false면 멘토링 현재 기수로 기억하지 않고 최근 목록에만 더한다(F96 행정 업무).
 */
export function CohortChooser({
  cohorts,
  value,
  onPick,
  variant,
  label,
  allLabel,
  bootcampValue,
  onPickBootcamp,
  remember = true,
  bootcampCaption = "과정 공통 + 모든 기수",
  className,
}: {
  cohorts: readonly StaffCohort[];
  value: string | undefined;
  onPick: (cohort: StaffCohort | null) => void;
  variant: "bar" | "field";
  label: string;
  allLabel?: string;
  bootcampValue?: string;
  onPickBootcamp?: (bootcamp: { id: string; name: string }) => void;
  remember?: boolean;
  /** '과정 전체' 줄 아래 설명 */
  bootcampCaption?: string;
  /** field 모양의 폭 바꾸기 (기본 w-64) */
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [showClosed, setShowClosed] = useState(false);
  const [bootcampId, setBootcampId] = useState<string | null>(null);
  const [recent, setRecent] = useState<string[]>([]);
  const all = pickableCohorts(cohorts);
  const current = all.find((c) => c.id === value);
  const visible = showClosed ? all : all.filter((c) => OPEN.includes(c.status) || c.id === value);
  const bootcamps = bootcampsOf(visible);
  const valueBootcampId = current?.bootcamp_id ?? (value ? undefined : bootcampValue);
  const selectedBootcamp =
    bootcamps.find((b) => b.id === bootcampId) ?? bootcamps.find((b) => b.id === valueBootcampId) ?? bootcamps[0];
  const wholeBootcamp = !value && bootcampValue ? bootcampsOf(all).find((b) => b.id === bootcampValue) : undefined;
  const term = q.trim();
  const words = term.split(/\s+/).filter(Boolean);
  const found = term ? all.filter((c) => words.every((w) => nameOf(c).includes(w))) : [];
  const recentCohorts = recent
    .map((id) => all.find((c) => c.id === id))
    .filter((c): c is StaffCohort => !!c && c.id !== value);

  const pick = (c: StaffCohort | null) => {
    setOpen(false);
    setQ("");
    if (c) (remember ? rememberCohort : pushRecentCohort)(c.id);
    onPick(c);
  };
  const pickBootcamp = (b: { id: string; name: string }) => {
    setOpen(false);
    setQ("");
    onPickBootcamp?.(b);
  };
  const onOpenChange = (next: boolean) => {
    setOpen(next);
    if (next) {
      setRecent(recentCohortIds());
      setBootcampId(null);
    }
  };
  const shown = current
    ? nameOf(current)
    : wholeBootcamp
      ? `${wholeBootcamp.name} · 과정 전체`
      : (allLabel ?? "기수를 골라 주세요");

  return (
    <PopoverPrimitive.Root open={open} onOpenChange={onOpenChange}>
      {variant === "bar" ? (
        <PopoverPrimitive.Trigger
          aria-label={label}
          className="flex items-center gap-2.5 rounded-lg bg-sidebar-accent py-1.5 pr-2.5 pl-3 text-left text-sidebar-accent-foreground outline-none hover:brightness-95 focus-visible:ring-2 focus-visible:ring-ring"
        >
          <BookOpen aria-hidden className="size-4 shrink-0" />
          <span className="flex flex-col">
            <span className="text-caption">{label}</span>
            <span className="text-body-strong">{shown}</span>
          </span>
          <ChevronDown aria-hidden className="size-4 shrink-0" />
        </PopoverPrimitive.Trigger>
      ) : (
        <PopoverPrimitive.Trigger
          aria-label={label}
          className={cn(
            "flex h-9 w-64 items-center gap-2 rounded-md border border-input bg-background px-3 text-left text-body text-foreground outline-none hover:bg-muted/40 focus-visible:ring-2 focus-visible:ring-ring",
            className,
          )}
        >
          <BookOpen aria-hidden className="size-4 shrink-0 text-muted-foreground" />
          <span className="min-w-0 flex-1 truncate">{shown}</span>
          <ChevronDown aria-hidden className="size-4 shrink-0 text-muted-foreground" />
        </PopoverPrimitive.Trigger>
      )}
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content
          align="start"
          sideOffset={6}
          aria-label="기수 고르기"
          className="z-50 flex w-[36rem] flex-col overflow-hidden rounded-2xl border border-border bg-popover shadow-lg"
        >
          <div className="flex flex-col gap-2.5 border-b border-border p-3">
            <label className="flex items-center gap-2 rounded-lg border border-border bg-background px-2.5 py-2 focus-within:ring-2 focus-within:ring-ring">
              <Search aria-hidden className="size-4 shrink-0 text-muted-foreground" />
              <input
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="과정·기수 검색 (예: 백엔드 12)"
                aria-label="과정·기수 검색"
                className="min-w-0 flex-1 bg-transparent text-body text-foreground outline-none placeholder:text-muted-foreground"
              />
            </label>
            {!term && (allLabel || recentCohorts.length > 0) ? (
              <div className="flex flex-wrap items-center gap-1.5">
                {allLabel ? (
                  <button
                    type="button"
                    aria-pressed={!value}
                    onClick={() => pick(null)}
                    className={cn(
                      "rounded-full border px-2.5 py-0.5 text-caption outline-none focus-visible:ring-2 focus-visible:ring-ring",
                      !value
                        ? "border-primary/50 bg-sidebar-accent text-caption-strong text-sidebar-accent-foreground"
                        : "border-border text-foreground hover:bg-sidebar-accent",
                    )}
                  >
                    {allLabel}
                  </button>
                ) : null}
                {recentCohorts.length > 0 ? (
                  <span className="ml-1 inline-flex items-center gap-1 text-caption text-muted-foreground">
                    <Clock aria-hidden className="size-3.5" />
                    최근
                  </span>
                ) : null}
                {recentCohorts.map((c) => (
                  <button
                    key={c.id}
                    type="button"
                    aria-label={`최근 ${nameOf(c)}`}
                    onClick={() => pick(c)}
                    className="rounded-full border border-border px-2.5 py-0.5 text-caption text-foreground outline-none hover:border-primary/40 hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    {nameOf(c)}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
          {term ? (
            <div className="flex max-h-80 flex-col overflow-y-auto p-2">
              {found.length === 0 ? (
                <p className="px-2.5 py-6 text-center text-body-sm text-muted-foreground">맞는 기수가 없어요.</p>
              ) : (
                found.map((c) => (
                  <CohortRow key={c.id} cohort={c} on={c.id === value} label={nameOf(c)} onPick={pick} />
                ))
              )}
            </div>
          ) : (
            <div className="grid h-80 grid-cols-[15rem_minmax(0,1fr)]">
              <ul aria-label="과정" className="flex flex-col overflow-y-auto border-r border-border bg-muted/40 p-2">
                {bootcamps.map((b) => {
                  const on = b.id === selectedBootcamp?.id;
                  const ongoing = b.cohorts.filter((c) => c.status === "ONGOING").length;
                  return (
                    <li key={b.id}>
                      <button
                        type="button"
                        aria-pressed={on}
                        onClick={() => setBootcampId(b.id)}
                        className={cn(
                          "flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-body outline-none focus-visible:ring-2 focus-visible:ring-ring",
                          on
                            ? "bg-card text-body-strong text-foreground shadow-sm"
                            : "text-muted-foreground hover:bg-card/60 hover:text-foreground",
                        )}
                      >
                        <span className="min-w-0 flex-1 truncate">{b.name}</span>
                        {ongoing > 0 ? (
                          <span className="rounded-full bg-success-subtle px-1.5 text-caption-strong text-success-text">
                            {ongoing}
                          </span>
                        ) : null}
                        <ChevronRight aria-hidden className="size-3.5 shrink-0 opacity-50" />
                      </button>
                    </li>
                  );
                })}
              </ul>
              <div
                role="group"
                aria-label={selectedBootcamp ? `${selectedBootcamp.name} 기수` : "기수"}
                className="flex flex-col overflow-y-auto p-2"
              >
                {selectedBootcamp && onPickBootcamp ? (
                  <button
                    type="button"
                    aria-pressed={!value && bootcampValue === selectedBootcamp.id}
                    aria-label={`${selectedBootcamp.name} 과정 전체`}
                    onClick={() => pickBootcamp({ id: selectedBootcamp.id, name: selectedBootcamp.name })}
                    className={cn(
                      "mb-1 flex items-center gap-2.5 rounded-lg border border-dashed border-border px-2.5 py-2 text-left outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring",
                      !value &&
                        bootcampValue === selectedBootcamp.id &&
                        "border-solid border-primary/40 bg-sidebar-accent text-sidebar-accent-foreground hover:bg-sidebar-accent",
                    )}
                  >
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="text-body-strong">과정 전체</span>
                      <span className="text-caption text-muted-foreground">{bootcampCaption}</span>
                    </span>
                    {!value && bootcampValue === selectedBootcamp.id ? <Check aria-hidden className="size-4" /> : null}
                  </button>
                ) : null}
                {selectedBootcamp ? (
                  selectedBootcamp.cohorts.map((c) => (
                    <CohortRow key={c.id} cohort={c} on={c.id === value} label={nameOf(c)} onPick={pick} short />
                  ))
                ) : (
                  <p className="px-2.5 py-6 text-center text-body-sm text-muted-foreground">
                    볼 수 있는 기수가 없어요.
                  </p>
                )}
              </div>
            </div>
          )}

          <div className="flex items-center justify-between border-t border-border px-3 py-2.5">
            <label className="inline-flex items-center gap-2 text-body-sm text-muted-foreground">
              <Switch checked={showClosed} onCheckedChange={setShowClosed} aria-label="종료된 기수도 보기" />
              종료된 기수도 보기
            </label>
            <span className="text-caption text-muted-foreground">
              {visible.length} / {all.length}개 기수
            </span>
          </div>
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  );
}

/**
 * 상단 막대의 현재 기수 선택기 (F59·F90·F94·F108).
 * 멘토링 화면(`/admin/mentoring/…?cohort=`)에서만 보이고, 고르면 그 메뉴의 그 기수 화면으로 간다.
 */
export function CohortPicker() {
  const location = useRouterState({ select: (s) => s.location });
  const navigate = useNavigate();
  const access = useQuery(staffAccessQuery);
  const cohortId = cohortIdOf(location.pathname, location.search as Record<string, unknown>);

  // 주소로 들어와도 마지막으로 본 기수로 기억한다
  useEffect(() => {
    if (cohortId) rememberCohort(cohortId);
  }, [cohortId]);

  if (!cohortId) return null;
  return (
    <>
      <CohortChooser
        variant="bar"
        label="현재 기수"
        cohorts={access.data?.cohorts ?? []}
        value={cohortId}
        onPick={(c) => {
          if (c) void navigate({ to: cohortSwitchPath(location.pathname), search: { cohort: c.id } });
        }}
      />
      <span aria-hidden className="mx-2 h-6 w-px bg-border" />
    </>
  );
}

/**
 * 디스코드 대시보드의 과정-기수 선택기 (F164): '과정 전체'면 과정 대시보드, 기수면 기수 대시보드.
 * 멘토링 현재 기수·행정 업무와 따로 기억한다.
 */
export function DiscordScopePicker() {
  const location = useRouterState({ select: (s) => s.location });
  const navigate = useNavigate();
  const access = useQuery(staffAccessQuery);
  if (location.pathname !== "/admin/discord/dashboard") return null;
  const search = location.search as Record<string, unknown>;
  const cohort = typeof search.cohort === "string" ? search.cohort : undefined;
  const bootcamp = typeof search.bootcamp === "string" ? search.bootcamp : undefined;
  const go = (next: { bootcamp?: string; cohort?: string }) => {
    rememberDashboardScope(next);
    void navigate({ to: "/admin/discord/dashboard", search: next });
  };
  return (
    <>
      <CohortChooser
        variant="bar"
        label="과정 / 기수"
        cohorts={access.data?.cohorts ?? []}
        value={cohort}
        bootcampValue={bootcamp}
        bootcampCaption="과정 대시보드"
        remember={false}
        onPick={(c) => {
          if (c) go({ cohort: c.id });
        }}
        onPickBootcamp={(b) => go({ bootcamp: b.id })}
      />
      <span aria-hidden className="mx-2 h-6 w-px bg-border" />
    </>
  );
}

/**
 * 행정 업무의 과정·기수 선택기 (F96): 계약은 기수 또는 '과정 전체', 멘토링 정산은 기수만(F104).
 * 주소 `?bootcamp=&cohort=`를 바꾸고, 화면마다(계약·정산) 멘토링 현재 기수와 따로 기억한다.
 */
export function AdminScopePicker() {
  const location = useRouterState({ select: (s) => s.location });
  const navigate = useNavigate();
  const access = useQuery(staffAccessQuery);
  if (!location.pathname.startsWith("/admin/administration/")) return null;
  const search = location.search as Record<string, unknown>;
  const cohort = typeof search.cohort === "string" ? search.cohort : undefined;
  const bootcamp = typeof search.bootcamp === "string" ? search.bootcamp : undefined;
  const settlements = location.pathname.startsWith("/admin/administration/settlements");
  const go = (next: { bootcamp?: string; cohort?: string }) => {
    rememberAdminScope(next);
    void navigate({ to: "/admin/administration/contracts", search: next });
  };
  const goSettlement = (id: string) => {
    rememberSettlementCohort(id);
    // 보던 달은 그대로 둔다
    const month = typeof search.month === "string" ? search.month : undefined;
    void navigate({ to: "/admin/administration/settlements", search: { cohort: id, month } });
  };
  return (
    <>
      <CohortChooser
        variant="bar"
        label={settlements ? "기수" : "과정 / 기수"}
        cohorts={access.data?.cohorts ?? []}
        value={cohort}
        bootcampValue={settlements ? undefined : bootcamp}
        remember={false}
        onPick={(c) => {
          if (!c) return;
          if (settlements) goSettlement(c.id);
          else go({ cohort: c.id });
        }}
        {...(settlements ? {} : { onPickBootcamp: (b: { id: string }) => go({ bootcamp: b.id }) })}
      />
      <span aria-hidden className="mx-2 h-6 w-px bg-border" />
    </>
  );
}

function CohortRow({
  cohort: c,
  on,
  label,
  short = false,
  onPick,
}: {
  cohort: StaffCohort;
  on: boolean;
  label: string;
  short?: boolean;
  onPick: (c: StaffCohort) => void;
}) {
  const status = COHORT_STATUS[c.status as CohortStatus] ?? COHORT_STATUS.ENDED;
  return (
    <button
      type="button"
      aria-pressed={on}
      aria-label={label}
      onClick={() => onPick(c)}
      className={cn(
        "flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-left outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring",
        on && "bg-sidebar-accent text-sidebar-accent-foreground hover:bg-sidebar-accent",
      )}
    >
      <span className="flex min-w-0 flex-1 flex-col">
        <span className={cn("truncate text-body", on ? "text-body-strong" : "text-foreground")}>
          {short ? `${c.cohort_number}기` : label}
        </span>
        <span className="text-caption text-muted-foreground">
          {dot(c.start_date)} ~ {dot(c.end_date)}
        </span>
      </span>
      <Badge variant={status.variant}>{status.label}</Badge>
      {on ? <Check aria-hidden className="size-4" /> : null}
    </button>
  );
}
