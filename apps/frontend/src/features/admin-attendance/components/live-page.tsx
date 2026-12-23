import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { Activity, CircleAlert, CircleCheck, RefreshCw, Search, Users } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { useDebounced } from "@/lib/use-debounced";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { attendanceLiveQuery, type AttendanceLive, type LiveStudent } from "../api";
import { HRD_STATUS, STATUS, filterStudents, hhmm, hrdDetail, noteChips, statusDetail, type LiveFilter } from "../live";
import { TodayCard } from "./today-card";

export interface LiveSearch {
  filter?: "pending";
  q?: string;
}

/** 출결 › 실시간 현황 (FA-3, Figma `실시간 현황 (FA-3 1차 초안)`, T69·F170) */
export function LivePage({ cohortId, search }: { cohortId: string; search: LiveSearch }) {
  const live = useQuery(attendanceLiveQuery(cohortId));
  const navigate = useNavigate();
  const [q, setQ] = useState(search.q ?? "");
  const debounced = useDebounced(q.trim());

  useEffect(() => {
    if ((search.q ?? "") === debounced) return;
    void navigate({
      to: "/admin/attendance/status",
      search: { ...search, cohort: cohortId, q: debounced || undefined },
      replace: true,
    });
  }, [debounced, search, navigate, cohortId]);

  if (live.isPending)
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );
  if (live.isError) return <ErrorState onRetry={() => void live.refetch()} />;
  const data = live.data;
  const t = data.today;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        icon={Activity}
        title="실시간 현황"
        meta={
          <span className="inline-flex flex-wrap items-center gap-1">
            <CircleCheck aria-hidden className="size-3.5 text-success-text" />
            {[
              formatKst(`${t.date}T12:00:00+09:00`, "M월 d일 (EEE)"),
              `수업 ${t.schedule.start}~${t.schedule.end}`,
              t.last_zep_event_at ? `마지막 ZEP 로그 ${hhmm(t.last_zep_event_at)}` : "ZEP 로그 없음",
              "15초마다 새로 고침",
            ].join(" · ")}
          </span>
        }
        actions={
          <Button variant="outline" onClick={() => void live.refetch()} disabled={live.isFetching}>
            <RefreshCw aria-hidden className={cn(live.isFetching && "animate-spin")} />
            새로고침
          </Button>
        }
      />
      {data.warnings.length ? <WarningBanner cohortId={cohortId} warnings={data.warnings} /> : null}
      <TodayCard today={t} />
      <SummaryTiles data={data} />
      <StudentTable
        cohortId={cohortId}
        data={data}
        filter={search.filter ?? "all"}
        q={search.q ?? ""}
        search={
          <div className="relative w-65">
            <Search aria-hidden className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              aria-label="수강생 검색"
              placeholder="이름·ZEP 닉네임 검색"
              value={q}
              maxLength={50}
              onChange={(e) => setQ(e.target.value)}
              className="pl-9"
            />
          </div>
        }
      />
    </div>
  );
}

function WarningBanner({ cohortId, warnings }: { cohortId: string; warnings: AttendanceLive["warnings"] }) {
  return (
    <div role="alert" className="flex items-center gap-3 rounded-2xl border border-warning/45 bg-warning/15 px-5 py-4">
      <CircleAlert aria-hidden className="size-6 shrink-0 text-warning-text" />
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <p className="text-body-strong text-foreground">출결 연동 설정 {warnings.length}개가 빠져 있어요</p>
        <p className="text-body-sm text-foreground">
          {warnings.map((w) => w.message.replace(/\.$/, "")).join(" · ")}. 설정하기 전까지 ZEP 기록과 알림이 동작하지
          않아요.
        </p>
      </div>
      <Button variant="outline" size="sm" asChild>
        <Link to="/admin/attendance/settings" search={{ cohort: cohortId }}>
          출결 설정 열기
        </Link>
      </Button>
    </div>
  );
}

function Tile({
  label,
  dot,
  value,
  unit,
  hint,
}: {
  label: string;
  dot: string;
  value: number;
  unit: ReactNode;
  hint: string;
}) {
  return (
    <div className="flex flex-col gap-2 rounded-2xl border border-border bg-card p-4 shadow-sm">
      <span className="flex items-center gap-2 text-caption text-muted-foreground">
        <span aria-hidden className={cn("size-1.5 rounded-full", dot)} />
        {label}
      </span>
      <span className="text-h2 text-foreground">
        {value}
        <span className="ml-1 text-body text-muted-foreground">{unit}</span>
      </span>
      <span className="text-caption text-muted-foreground">{hint}</span>
    </div>
  );
}

function SummaryTiles({ data }: { data: AttendanceLive }) {
  const m = data.summary;
  return (
    <section aria-label="요약" className="grid grid-cols-5 gap-4">
      <Tile
        label="수강 준비 완료"
        dot="bg-success"
        value={m.ready}
        unit={`/ ${m.monitored}명`}
        hint="ZEP 입실 + 카메라 ON"
      />
      <Tile
        label="휴식 중"
        dot="bg-warning"
        value={m.on_break_camera + m.on_break_zep}
        unit="명"
        hint={`카메라 OFF ${m.on_break_camera} · ZEP 퇴장 ${m.on_break_zep}`}
      />
      <Tile
        label="미입실"
        dot="bg-destructive"
        value={m.absent}
        unit="명"
        hint={`정상 입실 마감 ${data.today.schedule.entry_deadline} 지남`}
      />
      <Tile
        label="HRD-Net 입실"
        dot="bg-info"
        value={m.hrd_entered}
        unit={`/ ${m.monitored}명`}
        hint={`${data.today.hrd_fetched_at ? `${hhmm(data.today.hrd_fetched_at)} 조회` : "아직 조회 전"} · 퇴실 ${m.hrd_exited}`}
      />
      <Tile
        label="확인 필요"
        dot="bg-primary"
        value={m.needs_check}
        unit="명"
        hint={`경고 ${m.pending_today + m.pending_past} · 외출 ${m.outing_target} · 결석 ${m.absence_target} · 미퇴실 ${m.no_checkout}`}
      />
    </section>
  );
}

const COLS = ["w-[11%]", "w-[10%]", "w-[12%]", "w-[8%]", "w-[8%]", "w-[11%]", "w-[12%]", "w-[13%]", "w-[15%]"];
const HEAD = [
  "수강생",
  "HRD-Net 출결",
  "ZEP 수강",
  "ZEP",
  "카메라",
  "HRD-Net 입·퇴실",
  "ZEP 입실 완료",
  "오늘 휴식 · 불참",
  "특이사항",
];

function StudentTable({
  cohortId,
  data,
  filter,
  q,
  search,
}: {
  cohortId: string;
  data: AttendanceLive;
  filter: LiveFilter;
  q: string;
  search: ReactNode;
}) {
  const rows = filterStudents(data, filter, q);
  const pending = data.students.filter((s) => s.needs_check).length;
  const tabs: { value: LiveFilter; label: string; n: number }[] = [
    { value: "all", label: "전체", n: data.students.length },
    { value: "pending", label: "확인 필요", n: pending },
  ];
  return (
    <section aria-label="수강생" className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm">
      <div className="flex items-center gap-2 px-4 py-3">
        <nav aria-label="수강생 거르기">
          <ul className="flex gap-1">
            {tabs.map((tab) => (
              <li key={tab.value}>
                <Link
                  to="/admin/attendance/status"
                  search={(s) => ({ ...s, cohort: cohortId, filter: tab.value === "all" ? undefined : "pending" })}
                  aria-current={tab.value === filter ? "page" : undefined}
                  aria-label={`${tab.label} ${tab.n}`}
                  className={cn(
                    "inline-flex h-8 items-center gap-1.5 rounded-lg px-3 text-body outline-none focus-visible:ring-2 focus-visible:ring-ring",
                    tab.value === filter
                      ? "bg-primary/15 text-body-strong text-primary-text"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {tab.label}
                  <span>{tab.n}</span>
                </Link>
              </li>
            ))}
          </ul>
        </nav>
        <span className="flex-1" />
        {search}
      </div>
      {rows.length === 0 ? (
        <div className="border-t border-border">
          <EmptyState
            icon={Users}
            title={
              q
                ? "조건에 맞는 수강생이 없어요"
                : filter === "pending"
                  ? "확인이 필요한 수강생이 없어요"
                  : "수강 중인 수강생이 없어요"
            }
          />
        </div>
      ) : (
        <table className="w-full table-fixed border-t border-border">
          <colgroup>
            {COLS.map((c, i) => (
              <col key={i} className={c} />
            ))}
          </colgroup>
          <thead className="bg-muted">
            <tr>
              {HEAD.map((h) => (
                <th
                  key={h}
                  scope="col"
                  className="px-3 py-2.5 text-left text-caption font-normal whitespace-nowrap text-muted-foreground first:pl-4"
                >
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {rows.map((s) => (
              <StudentRow key={s.student_id} s={s} now={data.today.now} cohortId={cohortId} />
            ))}
          </tbody>
        </table>
      )}
      <div className="flex items-center gap-3 border-t border-border px-4 py-2.5 text-caption text-muted-foreground">
        <span className="flex-1">
          {data.students.length}명 중 {rows.length}명 표시
        </span>
        <span>
          휴식 = ZEP 퇴장·카메라 OFF(수업 시간 안) · 불참 = 1일 휴식 제한을 넘은 휴식 · 확인 필요 = 경고 결정
          대기·외출/결석 처리 대상·전날 미퇴실
        </span>
      </div>
    </section>
  );
}

function Two({ top, bottom }: { top: ReactNode; bottom: ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      {top}
      {bottom}
    </div>
  );
}

/** 한 줄 (배지 줄과 같은 높이) */
function Line({ children }: { children: ReactNode }) {
  return <span className="flex h-5 items-center gap-2">{children}</span>;
}

function Sub({ children }: { children: ReactNode }) {
  return <span className="truncate text-caption text-muted-foreground">{children}</span>;
}

function TimePair({ label, at }: { label: string; at: string | null }) {
  return (
    <span className="flex items-center gap-2 text-body-sm">
      <span className="w-14 shrink-0 text-caption text-muted-foreground">{label}</span>
      {at ? <span className="text-foreground tabular-nums">{at}</span> : <Badge variant="secondary">미확인</Badge>}
    </span>
  );
}

function StudentRow({ s, now, cohortId }: { s: LiveStudent; now: string; cohortId: string }) {
  const status = STATUS[s.zep_status];
  const detail = statusDetail(s, now);
  const hrd = s.hrd_status === "UNKNOWN" ? null : HRD_STATUS[s.hrd_status];
  const hrdSub = hrdDetail(s);
  const chips = noteChips(s);
  const paused = s.zep_status === "PAUSED";
  const ratio = s.break_limit_minutes ? s.break_minutes / s.break_limit_minutes : 0;
  return (
    <tr className="relative align-top transition-colors hover:bg-sidebar-accent dark:hover:bg-muted/50">
      <td className="py-3 pr-3 pl-4">
        <Two
          top={
            // 행 전체를 누르면 수강생 출결 상세 (F170 ④): 링크를 행 크기로 늘린다
            <Link
              to="/admin/attendance/students/$studentId"
              params={{ studentId: s.student_id }}
              search={{ cohort: cohortId }}
              className="truncate text-body-strong text-foreground outline-none after:absolute after:inset-0 focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset"
            >
              {s.name}
            </Link>
          }
          bottom={<Sub>{s.zep_nickname ?? "닉네임 없음"}</Sub>}
        />
      </td>
      <td className="px-3 py-3">
        <Two
          top={
            hrd ? (
              <Badge variant={hrd.variant} className="w-fit">
                {hrd.label}
              </Badge>
            ) : (
              <Line>
                <span className="text-muted-foreground">—</span>
              </Line>
            )
          }
          bottom={hrdSub ? <Sub>{hrdSub}</Sub> : null}
        />
      </td>
      <td className="px-3 py-3">
        <Two
          top={
            <Badge variant={status.variant} className="w-fit">
              {status.label}
            </Badge>
          }
          bottom={detail ? <Sub>{detail}</Sub> : null}
        />
      </td>
      <td className="px-3 py-3">
        <Two
          top={
            s.zep_online ? (
              <Badge variant="success" className="w-fit">
                ● 접속
              </Badge>
            ) : (
              <Badge variant="secondary" className="w-fit">
                ● 미접속
              </Badge>
            )
          }
          bottom={
            <Sub>{s.zep_changed_at ? `${hhmm(s.zep_changed_at)}${s.zep_online ? "부터" : " 퇴장"}` : "기록 없음"}</Sub>
          }
        />
      </td>
      <td className="px-3 py-3">
        {s.zep_online ? (
          <Two
            top={
              s.camera_on ? (
                <Badge variant="success" className="w-fit">
                  ● ON
                </Badge>
              ) : (
                <Badge variant="warning" className="w-fit">
                  ● OFF
                </Badge>
              )
            }
            bottom={s.camera_changed_at ? <Sub>{hhmm(s.camera_changed_at)}부터</Sub> : null}
          />
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </td>
      <td className="px-3 py-3">
        <Two
          top={<TimePair label="입실" at={s.hrd_entry_time} />}
          bottom={<TimePair label="퇴실" at={s.hrd_exit_time} />}
        />
      </td>
      <td className="px-3 py-3">
        <Two
          top={<TimePair label="입실" at={s.zep_entered_at ? hhmm(s.zep_entered_at) : null} />}
          bottom={<TimePair label="카메라 ON" at={s.ready_at ? hhmm(s.ready_at) : null} />}
        />
      </td>
      <td className="px-3 py-3">
        {paused ? (
          <span className="text-muted-foreground">—</span>
        ) : (
          <Two
            top={
              <Line>
                <span className="text-body-strong whitespace-nowrap text-foreground tabular-nums">
                  {s.break_minutes}{" "}
                  <span className="font-normal text-muted-foreground">/ {s.break_limit_minutes}분</span>
                </span>
                <span
                  role="meter"
                  aria-label="오늘 휴식"
                  aria-valuemin={0}
                  aria-valuemax={s.break_limit_minutes}
                  aria-valuenow={s.break_minutes}
                  className="h-1 w-8 shrink-0 overflow-hidden rounded-full bg-muted"
                >
                  <span
                    className={cn(
                      "block h-full rounded-full",
                      ratio > 1 ? "bg-destructive" : ratio >= 0.7 ? "bg-warning" : "bg-primary",
                    )}
                    style={{ width: `${Math.min(ratio, 1) * 100}%` }}
                  />
                </span>
              </Line>
            }
            bottom={
              s.non_participation_minutes > 0 ? (
                <span className="text-caption text-destructive-text">불참 {s.non_participation_minutes}분</span>
              ) : null
            }
          />
        )}
      </td>
      <td className="px-3 py-3 pr-4">
        {chips.length ? (
          <div className="flex flex-col items-start gap-1">
            {chips.map((c) => (
              <Badge key={c.label} variant={c.variant}>
                {c.label}
              </Badge>
            ))}
          </div>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </td>
    </tr>
  );
}
