import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess, StaffCohort } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { BotHealth, DiscordGuild } from "./api";
import type { BootcampDashboard, RoleStats, Upcoming } from "./dashboard";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const B1 = "01a1bf6f-0000-7000-8000-0000000000b1";
const B2 = "01a1bf6f-0000-7000-8000-0000000000b2";
const C12 = "01a1bf6f-0000-7000-8000-000000000c12";
const C13 = "01a1bf6f-0000-7000-8000-000000000c13";
const C11 = "01a1bf6f-0000-7000-8000-000000000c11";
const C01 = "01a1bf6f-0000-7000-8000-000000000c01";

function cohort(id: string, bootcamp: string, name: string, n: number, status = "ONGOING"): StaffCohort {
  return {
    id,
    bootcamp_id: bootcamp,
    bootcamp_name: name,
    cohort_number: n,
    start_date: "2026-06-01",
    end_date: "2026-12-31",
    status: status as StaffCohort["status"],
  };
}

const COHORTS = [
  cohort(C01, B2, "디자인", 1, "PLANNED"),
  cohort(C12, B1, "백엔드", 12),
  cohort(C13, B1, "백엔드", 13, "PLANNED"),
];

function access(codes: string[]): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [] })),
    cohorts: COHORTS,
  };
}

const ref = (id: string, n: number) => ({
  id,
  bootcamp_id: B1,
  bootcamp_name: "백엔드",
  bootcamp_code: "BE",
  cohort_number: n,
});
const TASK = { id: 3, name: "주간 만족도", task_type: "RESERVATION_MESSAGE" as const, cron_expression: "0 18 * * FRI" };
const ROLE_NUMBERS = {
  executions: 4,
  granted: 30,
  failed_executions: 1,
  target_count: 42,
  matched_count: 38,
  unmatched_count: 3,
  last_executed_at: "2026-12-09T01:00:00Z",
  last_status: "COMPLETED" as const,
};

function board(withTasks: boolean): BootcampDashboard {
  return {
    generated_at: "2026-12-09T03:00:00Z",
    bootcamp: { id: B1, name: "백엔드", code: "BE" },
    period_start: "2026-11-26",
    period_end: "2026-12-09",
    summary: {
      cohorts: { total: 2, preparing: 0, recruiting: 1, in_progress: 1 },
      unlinked_count: 1,
      today_executions: withTasks
        ? { total: 5, pending: 1, in_progress: 0, completed: 3, failed: 1, canceled: 0 }
        : null,
      unmatched_count: withTasks ? 3 : null,
    },
    cohorts: [
      {
        cohort: ref(C13, 13),
        stage: "RECRUITING",
        start_date: "2027-01-05",
        end_date: "2027-07-01",
        discord_guild_id: null,
        role: withTasks ? { ...ROLE_NUMBERS, target_count: null, matched_count: null, unmatched_count: null } : null,
        next_automation: null,
        failed_executions: withTasks ? 0 : null,
      },
      {
        cohort: ref(C12, 12),
        stage: "IN_PROGRESS",
        start_date: "2026-06-01",
        end_date: "2026-12-31",
        discord_guild_id: "1001",
        role: withTasks ? ROLE_NUMBERS : null,
        next_automation: withTasks ? { task: TASK, at: "2026-12-11T09:00:00Z" } : null,
        failed_executions: withTasks ? 2 : null,
      },
      {
        cohort: ref(C11, 11),
        stage: "FINISHED",
        start_date: "2025-12-01",
        end_date: "2026-05-31",
        discord_guild_id: null,
        role: null,
        next_automation: null,
        failed_executions: null,
      },
    ],
    messages: withTasks
      ? {
          totals: { executions: 4, completed: 3, failed: 1 },
          daily: [
            { date: "2026-12-08", completed: 2, failed: 0 },
            { date: "2026-12-09", completed: 1, failed: 1 },
          ],
          tasks: [
            {
              task: TASK,
              executions: 4,
              completed: 3,
              failed: 1,
              last_executed_at: "2026-12-09T09:00:00Z",
              last_status: "FAILED",
              last_failure_reason: "CHANNEL_NOT_FOUND",
            },
          ],
        }
      : null,
  };
}

const ROLE_STATS: RoleStats = {
  view: "COHORT",
  period_start: "2026-06-01",
  period_end: "2026-06-14",
  bootcamp: null,
  cohort: ref(C12, 12),
  totals: { ...ROLE_NUMBERS, cohort_count: 1, active_cohort_count: 0 },
  daily: [{ date: "2026-06-01", executions: 4, granted: 30, failed_executions: 1, unmatched_count: 3 }],
  bootcamp_rows: [],
  cohort_rows: [],
  phase_rows: [
    {
      ...ROLE_NUMBERS,
      phase: "COURSE",
      start_date: "2026-06-01",
      end_date: "2026-06-14",
      state: "ENDED",
    },
  ],
  active_cohorts: [],
};

const UPCOMING: Upcoming = {
  today: "2026-12-09",
  until: "2026-12-16",
  automations: [
    { kind: "MESSAGE", date: "2026-12-11", at: "2026-12-11T09:00:00Z", task: TASK, cohort: ref(C12, 12), phase: null },
  ],
  cohort_events: [{ kind: "START", date: "2026-12-14", cohort: ref(C13, 13) }],
};

const GUILD: DiscordGuild = {
  id: "1001",
  name: "백엔드 12기 서버",
  icon_url: null,
  approximate_member_count: 120,
  approximate_presence_count: 30,
  guild_type: "COHORT",
  cohort: { id: C12, bootcamp_id: B1, bootcamp_name: "백엔드", cohort_number: 12 },
};
const HEALTH: BotHealth = {
  guild_id: "1001",
  healthy: false,
  permissions: [{ permission: "ADMINISTRATOR", granted: false }],
  bot_top_role: "OZ 봇",
  role_checks: [],
  channel_checks: [],
};

const READ_ALL = ["discord.guild.read", "discord.task.read", "discord.guild_template.read"];

function mockApi(codes: string[] = READ_ALL) {
  const calls: string[] = [];
  const withTasks = codes.includes("discord.task.read");
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(access(codes))),
    http.get(apiUrl("/api/v1/admin/discord/dashboard/bootcamps/{bootcamp_id}"), ({ params, request }) => {
      calls.push(`bootcamp ${String(params.bootcamp_id)} ${new URL(request.url).searchParams.get("days")}`);
      return HttpResponse.json(board(withTasks));
    }),
    http.get(apiUrl("/api/v1/admin/discord/dashboard/role-automation-stats/bootcamps/{bootcamp_id}"), () =>
      HttpResponse.json({ ...ROLE_STATS, view: "BOOTCAMP", phase_rows: [] }),
    ),
    http.get(apiUrl("/api/v1/admin/discord/dashboard/role-automation-stats/cohorts/{cohort_id}"), () =>
      HttpResponse.json(ROLE_STATS),
    ),
    http.get(apiUrl("/api/v1/admin/discord/dashboard/upcoming"), ({ request }) => {
      const q = new URL(request.url).searchParams;
      calls.push(`upcoming ${q.get("bootcamp_id") ?? ""}${q.get("cohort_id") ?? ""}`);
      return HttpResponse.json(UPCOMING);
    }),
    http.get(apiUrl("/api/v1/admin/discord/guilds"), () => HttpResponse.json({ items: [GUILD] })),
    http.get(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/bot-health"), () => HttpResponse.json(HEALTH)),
    http.get(apiUrl("/api/v1/admin/discord/executions"), () =>
      HttpResponse.json({
        items: [
          {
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
            scheduled_at: null,
            dry_run: false,
            notify_nickname: false,
            message_body: null,
            result: null,
            error_message: null,
            started_at: null,
            finished_at: null,
            created_at: "2026-12-09T09:00:00Z",
          },
        ],
        total: 1,
        limit: 10,
        offset: 0,
      }),
    ),
    http.get(apiUrl("/api/v1/admin/discord/cohorts/{cohort_id}/guild-template-applications"), () =>
      HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0 }),
    ),
  );
  return calls;
}

describe("디스코드 대시보드 (FD-7a)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
    localStorage.clear();
  });

  it("처음엔 진행 중 기수가 있는 과정의 과정 대시보드", async () => {
    const calls = mockApi();
    await renderRoute("/admin/discord/dashboard");

    expect(await screen.findByText("백엔드 과정 기수들의 디스코드 운영 현황이에요.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "과정 / 기수" })).toHaveTextContent("백엔드 · 과정 전체");
    expect(calls).toContain(`bootcamp ${B1} 14`);
    await waitFor(() => expect(calls).toContain(`upcoming ${B1}`));

    // 요약 칸
    expect(screen.getByText("2개")).toBeInTheDocument();
    expect(screen.getByText("준비 0 · 모집 1 · 진행 1 · 서버 미연결 1")).toBeInTheDocument();
    expect(screen.getByText("5건")).toBeInTheDocument();
    expect(screen.getByText("3명")).toBeInTheDocument();

    // 기수별 현황: 종료 기수는 스위치로
    const table = screen.getByRole("table", { name: "기수별 현황" });
    expect(
      within(table)
        .getAllByRole("row")
        .map((r) => r.getAttribute("aria-label")),
    ).toEqual([null, "13기", "12기"]);
    const row12 = within(table).getByRole("row", { name: "12기" });
    expect(row12).toHaveTextContent("백엔드 12기 서버");
    expect(row12).toHaveTextContent("매칭 38/42 · 부여 30");
    expect(row12).toHaveTextContent("명단에 없음 3");
    expect(row12).toHaveTextContent("주간 만족도");
    expect(within(table).getByRole("row", { name: "13기" })).toHaveTextContent("미연결");
    await userEvent.click(screen.getByRole("switch", { name: "종료 기수도 보기" }));
    expect(within(table).getByRole("row", { name: "11기" })).toHaveTextContent("종료");

    // 추이와 작업별 표
    expect(screen.getByRole("list", { name: "날짜별 역할부여" })).toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: "12월 9일 성공 1 · 실패 1" })).toBeInTheDocument();
    const tasks = screen.getByRole("table", { name: "작업별 예약 메시지" });
    expect(within(tasks).getByRole("row", { name: "주간 만족도" })).toHaveTextContent("마지막 실패: 채널 없음");
    expect(screen.getByText("성공률 75%")).toBeInTheDocument();

    // 기간 바꾸기
    await userEvent.click(screen.getByRole("radio", { name: "30일" }));
    await waitFor(() => expect(calls).toContain(`bootcamp ${B1} 30`));

    // 7일 일정
    const upcoming = screen.getByRole("list", { name: "일정" });
    expect(within(upcoming).getByText("백엔드 13기 개강")).toBeInTheDocument();
  });

  it("기수 행을 누르면 그 기수 대시보드", async () => {
    mockApi();
    await renderRoute(`/admin/discord/dashboard?bootcamp=${B1}`);
    await userEvent.click(await screen.findByRole("row", { name: "12기" }));

    expect(await screen.findByText("백엔드 12기의 디스코드 서버·봇 작업 현황이에요.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "과정 / 기수" })).toHaveTextContent("백엔드 12기");
    const card = screen.getByRole("region", { name: "서버·봇 상태" });
    expect(within(card).getByText("백엔드 12기 서버")).toBeInTheDocument();
    expect(within(card).getByText("멤버 120명 · 접속 30명")).toBeInTheDocument();
    expect(await within(card).findByText("문제 1개")).toBeInTheDocument();

    const roles = screen.getByRole("region", { name: "역할부여 현황" });
    expect(within(roles).getByText("38 / 42")).toBeInTheDocument();
    expect(within(roles).getByRole("row", { name: "과정-기수" })).toHaveTextContent("끝남");

    const recent = await screen.findByRole("list", { name: "최근 실행" });
    expect(within(recent).getByRole("link")).toHaveAttribute(
      "href",
      `/admin/discord/tasks?task=3&tab=executions&run_cohort=${C12}`,
    );
    expect(await screen.findByText("이 기수 서버에 적용한 서버 템플릿이 없어요")).toBeInTheDocument();
    // 다음에 열면 마지막으로 고른 기수
    expect(localStorage.getItem("oz.admin.discord-dashboard-scope")).toBe(JSON.stringify({ cohort: C12 }));
  });

  it("서버 조회 권한만 있으면 작업 섹션을 숨긴다", async () => {
    mockApi(["discord.guild.read"]);
    await renderRoute(`/admin/discord/dashboard?bootcamp=${B1}`);
    expect(await screen.findByText("2개")).toBeInTheDocument();
    expect(screen.queryByText("오늘 실행")).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "실행 추이" })).not.toBeInTheDocument();

    await renderRoute(`/admin/discord/dashboard?cohort=${C12}`);
    expect(await screen.findByRole("region", { name: "서버·봇 상태" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "역할부여 현황" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "최근 실행" })).not.toBeInTheDocument();
  });

  it("연결한 서버에 봇이 없으면 그렇게 알려 준다", async () => {
    mockApi();
    server.use(http.get(apiUrl("/api/v1/admin/discord/guilds"), () => HttpResponse.json({ items: [] })));
    await renderRoute(`/admin/discord/dashboard?cohort=${C12}`);
    expect(
      await screen.findByText("연결된 서버(ID 1001)에 봇이 들어가 있지 않아 정보를 읽지 못했어요."),
    ).toBeInTheDocument();
  });

  it("선택기에서 다른 과정의 '과정 전체'를 고른다", async () => {
    const calls = mockApi();
    await renderRoute(`/admin/discord/dashboard?cohort=${C12}`);
    await userEvent.click(await screen.findByRole("button", { name: "과정 / 기수" }));
    await userEvent.click(screen.getByRole("button", { name: /디자인/ }));
    await userEvent.click(screen.getByRole("button", { name: "디자인 과정 전체" }));
    await waitFor(() => expect(calls).toContain(`bootcamp ${B2} 14`));
    expect(localStorage.getItem("oz.admin.discord-dashboard-scope")).toBe(JSON.stringify({ bootcamp: B2 }));
  });
});
