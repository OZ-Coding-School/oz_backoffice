import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ChevronLeft, ChevronRight, CircleCheck, SlidersHorizontal } from "lucide-react";
import type { ReactNode } from "react";

import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { HelpTip } from "@/components/ui/help-tip";
import { Spinner } from "@/components/ui/spinner";
import { studentQuery } from "@/features/admin-students/api";
import { dot, ENROLLMENT } from "@/features/admin-students/labels";
import { hasPermissionIn, staffAccessQuery, type StaffCohort } from "@/features/staff/api";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { calendarWeeks, hrdVariant, monthOf, shiftMonth, vacationShortRange, weekday } from "../student";
import { studentMonthQuery, type MonthDay, type StudentHeader, type StudentMonth } from "../student-api";
import { LinkSheet } from "./link-sheet";
import { StudentDayCard } from "./student-day";

export type DayTab = "histories" | "breaks" | "notes";

export interface StudentSearch {
  cohort: string;
  month?: string;
  date?: string;
  tab?: Exclude<DayTab, "histories">;
  check?: "pending";
  history?: string;
  /** 경고 결정 패널을 연 휴식 (T93) */
  break?: string;
  panel?: "link";
}

const PATH = "/admin/attendance/students/$studentId";

/** 출결 › 수강생 출결 상세 (FA-4, Figma `FA-4 수강생 출결 상세`, T70) */
export function StudentAttendancePage({ studentId, search }: { studentId: string; search: StudentSearch }) {
  const access = useQuery(staffAccessQuery);
  const navigate = useNavigate();
  const cohortId = search.cohort;
  const cohort = access.data?.cohorts.find((c) => c.id === cohortId);
  const query = useQuery(studentMonthQuery(cohortId, studentId, monthOf(search)));
  const data = query.data;
  const go = (next: StudentSearch) => void navigate({ to: PATH, params: { studentId }, search: next, replace: true });

  if (query.isPending)
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );
  if (query.isError || !data) return <ErrorState onRetry={() => void query.refetch()} />;

  const s = data.student;
  const day = search.date ?? (data.month === data.today.slice(0, 7) ? data.today : `${data.month}-01`);
  const canEditLink = !!access.data && !!cohort && hasPermissionIn(access.data, "attendance.roster.manage", cohort);
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        icon={SlidersHorizontal}
        title={s.name}
        meta={
          <span className="inline-flex flex-wrap items-center gap-1">
            <CircleCheck aria-hidden className="size-3.5 text-success-text" />
            {[
              cohort ? `${cohort.bootcamp_name} ${cohort.cohort_number}기` : null,
              ENROLLMENT[s.status as keyof typeof ENROLLMENT]?.label ?? s.status,
              s.zep_nickname ? `ZEP 닉네임 ${s.zep_nickname}` : "ZEP 닉네임 없음",
              s.hrd_trainee_id ? "HRD-Net 연결됨" : "HRD-Net 미연결",
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
        }
        actions={
          <Button variant="outline" asChild>
            <Link to="/admin/attendance/status" search={{ cohort: cohortId }}>
              <ChevronLeft aria-hidden />
              실시간 현황으로
            </Link>
          </Button>
        }
      />
      <InfoCard
        student={s}
        cohort={cohort}
        studentId={studentId}
        search={search}
        onEdit={canEditLink ? () => go({ ...search, panel: "link" }) : undefined}
      />
      <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,1fr)] gap-6">
        <MonthCalendar data={data} studentId={studentId} search={search} selected={day} />
        <MonthSummary data={data} />
      </div>
      <StudentDayCard
        cohortId={cohortId}
        studentId={studentId}
        studentName={s.name}
        day={day}
        today={data.today}
        monthWarnings={s.month_break_warnings}
        canManage={data.viewer.can_check}
        search={search}
      />
      {canEditLink ? (
        <LinkSheet
          open={search.panel === "link"}
          cohortId={cohortId}
          cohortName={cohort ? `${cohort.bootcamp_name} ${cohort.cohort_number}기` : ""}
          student={s}
          onClose={() => go({ ...search, panel: undefined })}
        />
      ) : null}
    </div>
  );
}

function Field({ label, help, children }: { label: string; help?: string; children: ReactNode }) {
  return (
    <div className="grid min-h-10 grid-cols-[136px_minmax(0,1fr)] items-center gap-3 border-b border-border/70 last:border-b-0">
      <dt className="flex items-center gap-1 text-body text-muted-foreground">
        {label}
        {help ? <HelpTip label={label}>{help}</HelpTip> : null}
      </dt>
      <dd className="min-w-0 text-body-strong text-foreground">{children}</dd>
    </div>
  );
}

function InfoCard({
  student: s,
  cohort,
  studentId,
  search,
  onEdit,
}: {
  student: StudentHeader;
  cohort: StaffCohort | undefined;
  studentId: string;
  search: StudentSearch;
  onEdit?: () => void;
}) {
  const academy = useQuery({ ...studentQuery(search.cohort, studentId), retry: false });
  const status = ENROLLMENT[s.status as keyof typeof ENROLLMENT];
  const discord = s.discord_user_id;
  return (
    <section
      aria-labelledby="student-info"
      className="grid grid-cols-2 gap-8 rounded-2xl border border-border bg-card p-6 shadow-sm"
    >
      <div className="flex flex-col gap-2">
        <h2 id="student-info" className="text-h3 text-foreground">
          수강생 정보
        </h2>
        <p className="text-caption-strong text-muted-foreground">기본 정보</p>
        <dl className="flex flex-col">
          <Field label="이름">{s.name}</Field>
          <Field label="과정 · 기수">
            {cohort ? (
              <>
                {cohort.bootcamp_name} {cohort.cohort_number}기
                <span className="ml-2 text-caption font-normal text-muted-foreground">
                  {dot(cohort.start_date)} ~ {dot(cohort.end_date)}
                </span>
              </>
            ) : (
              "—"
            )}
          </Field>
          <Field label="수강 상태">{status ? <Badge variant={status.badge}>{status.label}</Badge> : s.status}</Field>
          <Field label="생년월일">{academy.data?.birth_date ? dot(academy.data.birth_date) : "—"}</Field>
          <Field label="가입 계정">
            {academy.data ? (academy.data.member ? "연결됨" : "미가입") : "—"}
            {academy.data ? (
              <Link
                to="/admin/academy/students/$studentId"
                params={{ studentId }}
                search={{ cohort: search.cohort }}
                className="ml-2 text-caption font-normal text-primary-text hover:underline"
              >
                학사 › 수강생 상세에서 보기 ›
              </Link>
            ) : null}
          </Field>
          <Field
            label="이번 달 휴식 경고"
            help="이번 달 1회 휴식 제한을 넘어 경고 처리한 수예요. 그달 2회부터 외출 처리 대상이에요."
          >
            {s.month_break_warnings}회
          </Field>
        </dl>
      </div>
      <div className="flex flex-col gap-2">
        <div className="flex items-center justify-between">
          <p className="text-caption-strong text-muted-foreground">외부 연동</p>
          {onEdit ? (
            <Button variant="outline" size="sm" onClick={onEdit}>
              수정
            </Button>
          ) : null}
        </div>
        <dl className="flex flex-col">
          <Field
            label="ZEP 닉네임"
            help="과정코드_기수_이름으로 자동 저장해요. 동명이인은 끝에 A·B·C가 붙어요. 직접 고치면 '수동'이 되고 자동으로 다시 바꾸지 않아요."
          >
            {s.zep_nickname ?? "없음"}
            {s.zep_nickname_source ? (
              <Badge variant="secondary" className="ml-2">
                {s.zep_nickname_source === "auto" ? "자동" : "수동"}
              </Badge>
            ) : null}
            {s.duplicate_name ? (
              <Badge variant="info" className="ml-1">
                동명이인
              </Badge>
            ) : null}
          </Field>
          <Field label="Discord" help="수강생 DM을 보낼 Discord 사용자 ID예요.">
            {discord ? `ID ${discord.slice(0, 4)}…${discord.slice(-4)}` : "없음"}
          </Field>
          <Field label="HRD 훈련생 ID" help="명단 동기화가 Airtable 고유 ID로 채워요. 여기서는 고칠 수 없어요.">
            {s.hrd_trainee_id ?? "없음"}
            <Badge variant={s.hrd_trainee_id ? "success" : "warning"} className="ml-2">
              {s.hrd_trainee_id ? "연결됨" : "미연결"}
            </Badge>
          </Field>
          <Field
            label="일시 감시 제외"
            help="이 기간에는 ZEP 기록과 알림에서 빠져요. 승인된 휴가 날도 자동으로 감시 제외예요."
          >
            {s.paused_from
              ? `${dot(s.paused_from)} ~ ${s.paused_until ? dot(s.paused_until) : ""}${s.pause_reason ? ` · ${s.pause_reason}` : ""}`
              : "없음"}
            {s.upcoming_vacation ? ` · 휴가 ${vacationShortRange(s.upcoming_vacation)} 자동 감시 제외` : null}
          </Field>
        </dl>
      </div>
    </section>
  );
}

function Card({ children, label }: { children: ReactNode; label: string }) {
  return (
    <section aria-label={label} className="flex flex-col gap-4 rounded-2xl border border-border bg-card p-6 shadow-sm">
      {children}
    </section>
  );
}

const WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"];

function MonthCalendar({
  data,
  studentId,
  search,
  selected,
}: {
  data: StudentMonth;
  studentId: string;
  search: StudentSearch;
  selected: string;
}) {
  const weeks = calendarWeeks(data.days);
  const [y, m] = data.month.split("-");
  const move = (n: number) => ({
    ...search,
    month: shiftMonth(data.month, n),
    date: undefined,
    history: undefined,
    break: undefined,
  });
  return (
    <Card label="달력">
      <div className="flex items-center gap-2">
        <Button variant="outline" size="sm" className="px-2" aria-label="이전 달" asChild>
          <Link to={PATH} params={{ studentId }} search={move(-1)}>
            <ChevronLeft />
          </Link>
        </Button>
        <h2 className="text-h3 text-foreground">
          {y}년 {Number(m)}월
        </h2>
        <Button variant="outline" size="sm" className="px-2" aria-label="다음 달" asChild>
          <Link to={PATH} params={{ studentId }} search={move(1)}>
            <ChevronRight />
          </Link>
        </Button>
      </div>
      <p className="-mt-2 text-body-sm text-muted-foreground">
        날마다 HRD-Net 출결과 경고 결정 대기·메모를 보여 줘요. 날짜를 누르면 아래에서 그날 기록을 볼 수 있어요.
      </p>
      <table className="w-full table-fixed border-collapse">
        <thead>
          <tr>
            {WEEKDAYS.map((w, i) => (
              <th
                key={w}
                scope="col"
                className={cn(
                  "pb-2 text-caption font-normal",
                  i === 0 ? "text-destructive-text" : i === 6 ? "text-info-text" : "text-muted-foreground",
                )}
              >
                {w}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {weeks.map((week, i) => (
            <tr key={i}>
              {week.map((d, j) =>
                d ? (
                  <DayCell
                    key={d.date}
                    d={d}
                    today={data.today}
                    selected={selected === d.date}
                    link={{ ...search, month: data.month, date: d.date, history: undefined, break: undefined }}
                    studentId={studentId}
                  />
                ) : (
                  <td key={j} className="h-19 border border-border bg-muted/50" />
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function DayCell({
  d,
  today,
  selected,
  link,
  studentId,
}: {
  d: MonthDay;
  today: string;
  selected: boolean;
  link: StudentSearch;
  studentId: string;
}) {
  const wd = weekday(d.date);
  const red = wd === 0 || d.no_class_reason === "public_holiday";
  const isToday = d.date === today;
  const future = d.date > today;
  return (
    <td className={cn("h-19 border border-border p-0 align-top", !d.class_day && "bg-muted/40")}>
      <Link
        to={PATH}
        params={{ studentId }}
        search={link}
        aria-label={formatKst(`${d.date}T12:00:00+09:00`, "M월 d일")}
        aria-current={selected ? "date" : undefined}
        className={cn(
          "flex h-full min-h-19 flex-col gap-1 p-2 outline-none hover:bg-accent/50 focus-visible:ring-2 focus-visible:ring-ring",
          selected && "ring-2 ring-primary ring-inset",
        )}
      >
        <span className="flex items-center gap-1">
          <span
            className={cn(
              "text-body-sm",
              red ? "text-destructive-text" : wd === 6 ? "text-info-text" : "text-foreground",
            )}
          >
            {Number(d.date.slice(8))}
          </span>
          {isToday ? <Badge variant="primary">오늘</Badge> : null}
          {d.holiday_name ? (
            <span className="truncate text-caption text-destructive-text">{d.holiday_name}</span>
          ) : null}
        </span>
        {d.hrd?.status_name ? (
          <Badge variant={hrdVariant(d.hrd.status_name)} className="w-fit">
            {d.hrd.status_name}
          </Badge>
        ) : isToday && d.hrd?.entry_time ? (
          <Badge variant="info" className="w-fit">
            입실
          </Badge>
        ) : null}
        {d.vacation && d.hrd?.status_name !== "휴가" ? (
          <Badge variant="info" className="w-fit">
            휴가
          </Badge>
        ) : null}
        {d.pending_warnings > 0 && !future ? (
          <Badge variant="violet" className="w-fit">
            경고 결정 {d.pending_warnings}
          </Badge>
        ) : null}
        {d.note_count > 0 ? (
          <Badge variant="secondary" className="w-fit">
            메모 {d.note_count}
          </Badge>
        ) : null}
      </Link>
    </td>
  );
}

function SummaryRow({ label, help, children }: { label: string; help?: string; children: ReactNode }) {
  return (
    <div className="flex min-h-10 items-center justify-between gap-3 border-t border-border/70 pt-2">
      <span className="flex items-center gap-1 text-body text-muted-foreground">
        {label}
        {help ? <HelpTip label={label}>{help}</HelpTip> : null}
      </span>
      <span className="flex items-center gap-1.5 text-body-strong text-foreground">{children}</span>
    </div>
  );
}

const HRD_SLOTS = ["출석", "지각", "조퇴", "외출", "결석"];

function MonthSummary({ data }: { data: StudentMonth }) {
  const s = data.summary;
  const ratio = s.class_days ? s.class_days_elapsed / s.class_days : 0;
  const count = (name: string) => s.hrd.find((h) => h.name === name)?.count ?? 0;
  const others = s.hrd.filter((h) => !HRD_SLOTS.includes(h.name));
  return (
    <Card label="이달 요약">
      <div className="flex items-center justify-between">
        <h2 className="text-h3 text-foreground">{Number(data.month.slice(5))}월 요약</h2>
        <span className="text-caption text-muted-foreground">오늘까지</span>
      </div>
      <div className="flex flex-col gap-2">
        <div className="flex items-center justify-between">
          <span className="flex items-center gap-1 text-body text-muted-foreground">
            수업일
            <HelpTip label="수업일">수업 요일에서 공휴일·휴강일을 뺀 날이에요.</HelpTip>
          </span>
          <span className="text-body-strong text-foreground">
            {s.class_days_elapsed}
            <span className="font-normal text-muted-foreground"> / {s.class_days}일</span>
          </span>
        </div>
        <span className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
          <span className="block h-full rounded-full bg-primary" style={{ width: `${ratio * 100}%` }} />
        </span>
      </div>
      <div className="flex flex-col gap-2">
        <span className="flex items-center gap-1 text-body text-muted-foreground">
          HRD-Net 출결
          <HelpTip label="HRD-Net 출결">HRD-Net에 기록된 출결이에요. 당일 값은 퇴실 전까지 바뀔 수 있어요.</HelpTip>
        </span>
        <div className="grid grid-cols-5 gap-2">
          {HRD_SLOTS.map((name) => (
            <div key={name} className="flex flex-col items-center gap-1 rounded-lg border border-border py-2">
              <Badge variant={hrdVariant(name)}>{name}</Badge>
              <span className="text-h3 text-foreground">{count(name)}</span>
            </div>
          ))}
        </div>
        {others.length ? (
          <span className="text-caption text-muted-foreground">
            {others.map((o) => `${o.name} ${o.count}`).join(" · ")}
          </span>
        ) : null}
      </div>
      <div className="flex flex-col gap-2">
        <SummaryRow label="경고 결정 대기" help="1회 휴식 제한을 넘어 경고 처리 여부를 아직 고르지 않은 휴식이에요.">
          <Badge variant="violet">{s.pending_total}건</Badge>
          <span className="text-caption font-normal text-muted-foreground">오늘 {s.pending_today}</span>
        </SummaryRow>
        <SummaryRow
          label="휴식 경고"
          help="이달 1회 휴식 제한을 넘어 경고 처리한 수예요. 그달 2회부터 외출 처리 대상이에요."
        >
          {s.break_warnings}회
        </SummaryRow>
        <SummaryRow label="휴가 사용" help="이달 승인된 휴가를 쓴 날이에요. 그날은 자동으로 감시 제외예요.">
          {s.vacation_days}일
        </SummaryRow>
        <SummaryRow label="하루 휴식" help="입실을 마친 수업일만 계산해요.">
          {s.break_average_minutes === null ? (
            "—"
          ) : (
            <>
              평균 {s.break_average_minutes}분
              <span className="text-caption font-normal text-muted-foreground">
                최대 {s.break_max_minutes}분 · 제한 {s.break_limit_minutes}분
              </span>
            </>
          )}
        </SummaryRow>
        <SummaryRow label="메모">이번 달 {data.days.reduce((n, d) => n + d.note_count, 0)}개</SummaryRow>
      </div>
    </Card>
  );
}
