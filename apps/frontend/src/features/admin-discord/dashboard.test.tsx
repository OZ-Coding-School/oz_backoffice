import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess, StaffCohort } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { Execution } from "./bot-tasks";
import { dashboardBootcamps, type BootcampDashboard, type Upcoming } from "./dashboard";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const B1 = "01a1bf6f-0000-7000-8000-0000000000b1";
const B2 = "01a1bf6f-0000-7000-8000-0000000000b2";
const B3 = "01a1bf6f-0000-7000-8000-0000000000b3";
const C12 = "01a1bf6f-0000-7000-8000-000000000c12";
const C13 = "01a1bf6f-0000-7000-8000-000000000c13";
const C01 = "01a1bf6f-0000-7000-8000-000000000c01";
const C99 = "01a1bf6f-0000-7000-8000-000000000c99";

function cohort(id: string, bootcamp: string, name: string, n: number, start: string, end: string): StaffCohort {
  return {
    id,
    bootcamp_id: bootcamp,
    bootcamp_name: name,
    cohort_number: n,
    start_date: start,
    end_date: end,
    status: start <= "2026-12-09" ? "ONGOING" : "PLANNED",
  } as StaffCohort;
}

const COHORTS = [
  cohort(C01, B2, "디자인", 1, "2027-02-01", "2027-07-31"),
  cohort(C12, B1, "백엔드", 12, "2026-06-01", "2026-12-31"),
  cohort(C13, B1, "백엔드", 13, "2027-01-05", "2027-07-01"),
  // 종료된 과정은 고를 수 없다
  { ...cohort(C99, B3, "데이터", 3, "2026-01-01", "2026-06-30"), status: "ENDED" } as StaffCohort,
];

function access(codes: string[]): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [] })),
    cohorts: COHORTS,
  } as StaffAccess;
}

const ref = (id: string, n: number) => ({
  id,
  bootcamp_id: B1,
  bootcamp_name: "백엔드",
  bootcamp_code: "BE",
  cohort_number: n,
});
const TASK = { id: 3, name: "주간 만족도", task_type: "RESERVATION_MESSAGE" as const, cron_expression: "0 18 * * FRI" };
const ROLE_TASK = { id: 9, name: "12기 역할부여", task_type: "ROLE_AUTOMATION" as const, cron_expression: "0 * * * *" };

function board(withTasks: boolean): BootcampDashboard {
  return {
    generated_at: "2026-12-09T03:00:00Z",
    bootcamp: { id: B1, name: "백엔드", code: "BE" },
    summary: {
      bot: {
        cohorts: { total: 2, preparing: 0, recruiting: 1, in_progress: 1 },
        registered: 1,
        unlinked: 1,
        missing: 0,
        unknown: 0,
      },
      today: withTasks ? { completed: 3, failed: 1, running: 0, scheduled: 2 } : null,
      issue_count: withTasks ? 2 : null,
    },
    issues: withTasks
      ? [
          {
            kind: "FAILED",
            task: TASK,
            cohort: ref(C12, 12),
            at: "2026-12-09T00:00:00Z",
            execution_id: "e1",
            status: "FAILED",
            failure_reason: "CHANNEL_NOT_FOUND",
            failure_category: "SETTING",
            bot_state: null,
          },
          {
            kind: "NOT_READY",
            task: ROLE_TASK,
            cohort: ref(C13, 13),
            at: "2026-12-09T05:00:00Z",
            execution_id: null,
            status: null,
            failure_reason: null,
            failure_category: null,
            bot_state: "UNLINKED",
          },
        ]
      : null,
    today: withTasks
      ? [
          {
            task: ROLE_TASK,
            cohort: ref(C12, 12),
            runs: [{ execution_id: "e2", at: "2026-12-09T00:00:00Z", status: "COMPLETED", failure_reason: null }],
            scheduled: ["2026-12-09T05:00:00Z"],
          },
        ]
      : null,
    trend: withTasks
      ? {
          start: "2026-11-26",
          end: "2026-12-09",
          daily: [
            { date: "2026-12-08", completed: 2, failed: 0 },
            { date: "2026-12-09", completed: 1, failed: 1 },
          ],
          failures: [{ category: "SETTING", count: 1 }],
        }
      : null,
    cohorts: [
      {
        cohort: ref(C12, 12),
        stage: "IN_PROGRESS",
        start_date: "2026-06-01",
        end_date: "2026-12-31",
        recruitment_start_date: null,
        guild: { guild_id: "1001", name: "백엔드 12기 서버", member_count: 120, bot_state: "REGISTERED" },
        roster_count: 40,
        role_readable: withTasks,
        last_role_run: withTasks
          ? {
              execution_id: "e2",
              executed_at: "2026-12-09T00:00:00Z",
              target_count: 42,
              matched_count: 38,
              granted_count: 30,
              grant_failed_count: 0,
              unmatched_count: 3,
              invalid_nickname_count: 1,
              other_cohort_count: 0,
            }
          : null,
        application_readable: true,
        last_application: {
          id: "a1",
          template_name: "백엔드 기본",
          status: "COMPLETED",
          created_at: "2026-12-01T01:00:00Z",
          finished_at: "2026-12-01T01:02:00Z",
        },
      },
      {
        cohort: ref(C13, 13),
        stage: "RECRUITING",
        start_date: "2027-01-05",
        end_date: "2027-07-01",
        recruitment_start_date: "2026-12-01",
        guild: { guild_id: null, name: null, member_count: null, bot_state: "UNLINKED" },
        roster_count: withTasks ? 0 : null,
        role_readable: withTasks,
        last_role_run: null,
        application_readable: true,
        last_application: null,
      },
    ],
  } as BootcampDashboard;
}

const UPCOMING: Upcoming = {
  today: "2026-12-09",
  until: "2026-12-16",
  automations: [
    { kind: "MESSAGE", date: "2026-12-11", at: "2026-12-11T09:00:00Z", task: TASK, cohort: ref(C12, 12), phase: null },
  ],
  cohort_events: [{ kind: "START", date: "2026-12-14", cohort: ref(C13, 13) }],
} as Upcoming;

const RECENT = {
  id: "e1",
  task: { id: 3, name: "주간 만족도", task_type: "RESERVATION_MESSAGE" },
  target_id: 1,
  cohort: null,
  guild_id: null,
  execution_by: "AUTO",
  executed_by: null,
  status: "FAILED",
  failure_reason: "CHANNEL_NOT_FOUND",
  failure_category: "SETTING",
  attempt: 1,
  progress: null,
  scheduled_at: "2026-12-09T00:00:00Z",
  dry_run: false,
  notify_nickname: false,
  message_body: null,
  result: null,
  error_message: null,
  started_at: null,
  finished_at: null,
  created_at: "2026-12-09T00:00:00Z",
} as Execution;

const READ_ALL = ["discord.guild.read", "discord.task.read", "discord.guild_template.read"];

function mockApi(codes: string[] = READ_ALL) {
  const calls: string[] = [];
  const withTasks = codes.includes("discord.task.read");
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(access(codes))),
    http.get(apiUrl("/api/v1/admin/discord/dashboard/bootcamps/{bootcamp_id}"), ({ params }) => {
      calls.push(`bootcamp ${String(params.bootcamp_id)}`);
      return HttpResponse.json(board(withTasks));
    }),
    http.get(apiUrl("/api/v1/admin/discord/dashboard/upcoming"), ({ request }) => {
      calls.push(`upcoming ${new URL(request.url).searchParams.get("bootcamp_id") ?? ""}`);
      return HttpResponse.json(UPCOMING);
    }),
    http.get(apiUrl("/api/v1/admin/discord/executions"), ({ request }) => {
      const q = new URL(request.url).searchParams;
      calls.push(`executions ${q.get("cohort_id") ?? ""} ${q.get("limit") ?? ""}`);
      return HttpResponse.json({ items: [RECENT], total: 1, limit: 5, offset: 0 });
    }),
  );
  return calls;
}

describe("디스코드 대시보드 (FD-7a)", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-09T03:00:00Z"));
    resetAuth();
    mockSignedIn(ADMIN);
    localStorage.clear();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("고를 수 있는 과정은 종료 전 기수가 있는 과정, 진행 중 먼저", () => {
    const list = dashboardBootcamps(COHORTS, "2026-12-09");
    expect(list.map((b) => b.name)).toEqual(["백엔드", "디자인"]);
    expect(list[0]?.ongoing).toBe(1);
  });

  it("처음엔 진행 중 기수가 있는 과정, 요약·문제·오늘·추이·기수별 현황", async () => {
    const calls = mockApi();
    await renderRoute("/admin/discord/dashboard");
    expect(await screen.findByRole("heading", { name: "백엔드 대시보드" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "과정: 백엔드" })).toBeInTheDocument();
    expect(calls).toContain(`bootcamp ${B1}`);
    await waitFor(() => expect(calls).toContain(`upcoming ${B1}`));

    // 요약 3칸
    expect(screen.getByText("봇 등록 현황")).toBeInTheDocument();
    expect(screen.getByText("진행 중 1 · 모집·베이스캠프 1 — 서버 미연결 1", { exact: false })).toBeInTheDocument();
    expect(screen.getByText("오늘 작업")).toBeInTheDocument();
    expect(screen.getByText("실패 1 · 남은 예정 2")).toBeInTheDocument();
    expect(screen.getAllByText("2건").length).toBeGreaterThan(0);

    // 확인할 문제: 실패는 실행 이력으로, 준비 안 됨은 서버 연결로
    const issues = screen.getByRole("list", { name: "확인할 문제" });
    const items = within(issues).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("주간 만족도");
    expect(within(items[0]!).getByRole("link", { name: "작업 보기" })).toHaveAttribute(
      "href",
      `/admin/discord/tasks?task=3&tab=executions&run_cohort=${C12}`,
    );
    expect(within(items[1]!).getByRole("link", { name: "서버 보기" })).toHaveAttribute(
      "href",
      "/admin/discord/guilds?linked=unlinked",
    );

    // 오늘 실행
    expect(within(screen.getByRole("list", { name: "오늘 실행" })).getAllByRole("listitem")[0]).toHaveAccessibleName(
      "12기 역할부여 12기: 09:00 완료, 14:00 예정",
    );
    // 14일 추이
    expect(screen.getByRole("listitem", { name: "12월 9일 성공 1 · 실패 1" })).toBeInTheDocument();
    // 7일 일정
    expect(within(screen.getByRole("list", { name: "일정" })).getByText("백엔드 13기 개강")).toBeInTheDocument();

    // 기수별 현황
    const table = screen.getByRole("table", { name: "기수별 현황" });
    const row12 = within(table).getByRole("row", { name: "12기" });
    expect(row12).toHaveTextContent("백엔드 12기 서버");
    expect(row12).toHaveTextContent("멤버 120명");
    expect(row12).toHaveTextContent("명단 40명 · 일치 38");
    expect(row12).toHaveTextContent("명단에 없음 3 · 닉네임 오류 1");
    expect(row12).toHaveTextContent("백엔드 기본");
    const row13 = within(table).getByRole("row", { name: "13기" });
    expect(row13).toHaveTextContent("서버 미연결");
    expect(row13).toHaveTextContent("역할부여 기록 없음");
    expect(row13).toHaveTextContent("적용 안 함");
  });

  it("기수 행을 누르면 패널에 서버·역할부여·서버 구성·최근 실행", async () => {
    const calls = mockApi();
    await renderRoute(`/admin/discord/dashboard?bootcamp=${B1}`);
    const table = await screen.findByRole("table", { name: "기수별 현황" });
    await userEvent.click(within(table).getByRole("row", { name: "12기" }));
    const panel = await screen.findByRole("dialog", { name: "백엔드 12기" });
    expect(within(panel).getByRole("link", { name: "서버 보기" })).toHaveAttribute(
      "href",
      "/admin/discord/guilds?guild=%221001%22",
    );
    expect(within(panel).getByRole("link", { name: "적용 보기" })).toHaveAttribute(
      "href",
      "/admin/discord/guilds?guild=%221001%22&tab=templates&application=a1",
    );
    expect(within(panel).getByText("38명 · 부여 30명")).toBeInTheDocument();
    const recent = await within(panel).findByRole("list", { name: "최근 실행" });
    expect(within(recent).getByRole("link")).toHaveAttribute(
      "href",
      `/admin/discord/tasks?task=3&tab=executions&run_cohort=${C12}`,
    );
    expect(calls).toContain(`executions ${C12} 5`);
  });

  it("과정 선택기로 다른 과정으로, 고른 과정을 기억한다", async () => {
    const calls = mockApi();
    await renderRoute("/admin/discord/dashboard");
    await userEvent.click(await screen.findByRole("button", { name: "과정: 백엔드" }));
    const list = await screen.findByRole("list", { name: "과정" });
    expect(within(list).queryByText("데이터")).not.toBeInTheDocument();
    await userEvent.click(within(list).getByRole("button", { name: /디자인/ }));
    await waitFor(() => expect(calls).toContain(`bootcamp ${B2}`));
    expect(localStorage.getItem("oz.admin.discord-dashboard-bootcamp")).toBe(B2);
  });

  it("작업 조회 권한이 없으면 서버 칸만", async () => {
    mockApi(["discord.guild.read"]);
    await renderRoute(`/admin/discord/dashboard?bootcamp=${B1}`);
    expect(await screen.findByText("봇 등록 현황")).toBeInTheDocument();
    expect(screen.queryByText("오늘 작업")).not.toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "확인할 문제" })).not.toBeInTheDocument();
    expect(screen.queryByText("최근 14일 실행 추이")).not.toBeInTheDocument();
    const table = screen.getByRole("table", { name: "기수별 현황" });
    expect(within(table).queryByRole("columnheader", { name: "명단 대비" })).not.toBeInTheDocument();
  });
});
