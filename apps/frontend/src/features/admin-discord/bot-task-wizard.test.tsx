import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { BotTaskCreate, BotTaskDetail, BotTaskUpdate } from "./bot-tasks";
import type { MessageTemplate } from "./message-templates";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const COHORT_ID = "0b9e8c2a-2222-4c3d-8e9f-000000000012";
const PATH = "/admin/discord/tasks";

function access(codes: string[], global = true): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({
      code,
      is_global: global,
      bootcamp_ids: [],
      cohort_ids: global ? [] : [COHORT_ID],
    })),
    cohorts: [
      {
        id: COHORT_ID,
        bootcamp_id: "b1",
        bootcamp_name: "백엔드",
        cohort_number: 12,
        start_date: "2026-11-01",
        end_date: "2027-04-30",
        status: "ONGOING",
      },
    ],
  };
}

const TEMPLATE: MessageTemplate = {
  id: "t1",
  scope: "ALL",
  bootcamp_id: null,
  cohort_id: null,
  bootcamp_name: null,
  cohort_number: null,
  name: "주간 설문 안내",
  description: null,
  category: "WEEKLY_SATISFACTION",
  body: "{기수} 설문: {설문}",
  variables: [
    { name: "설문", type: "URL", input: "COHORT", default: null, options: [], description: null },
    { name: "마감", type: "TEXT", input: "TASK", default: null, options: [], description: null },
  ],
  created_at: null,
  updated_at: null,
};

function detail(extra: Partial<BotTaskDetail>): BotTaskDetail {
  return {
    id: 7,
    name: "새 작업",
    description: null,
    task_type: "ROLE_AUTOMATION",
    target_type: "COHORT",
    schedule_type: "CRON",
    cron_expression: "0 10 * * *",
    once_scheduled_at: null,
    result_channel_name: null,
    message_body: null,
    target_channel_name: null,
    template_id: null,
    template_bootcamp_id: null,
    template_cohort_id: null,
    message_variables: [],
    message_values: null,
    send_stages: null,
    send_until: null,
    is_active: true,
    created_at: null,
    updated_at: null,
    targets: [],
    guild_target: null,
    executions: [],
    ...extra,
  };
}

function mockApi({ codes = ["discord.task.read", "discord.task.manage"], task = detail({}) } = {}) {
  const calls: { method: string; body?: unknown }[] = [];
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(access(codes))),
    http.get(apiUrl("/api/v1/admin/discord/bot-tasks"), () =>
      HttpResponse.json({
        items: [],
        total: 0,
        limit: 50,
        offset: 0,
        counts: { ROLE_AUTOMATION: 0, RESERVATION_MESSAGE: 0, ALUMNI: 0 },
      }),
    ),
    http.get(apiUrl("/api/v1/admin/discord/bot-tasks/{task_id}"), () => HttpResponse.json(task)),
    http.get(apiUrl("/api/v1/admin/discord/bot-tasks/{task_id}/next-runs"), () => HttpResponse.json({ items: [] })),
    http.get(apiUrl("/api/v1/admin/discord/executions"), () =>
      HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0 }),
    ),
    http.get(apiUrl("/api/v1/admin/discord/message-templates"), () =>
      HttpResponse.json({
        items: [TEMPLATE],
        total: 1,
        limit: 50,
        offset: 0,
        counts: { ALL: 1, BOOTCAMP: 0, COHORT: 0 },
      }),
    ),
    http.get(apiUrl("/api/v1/admin/discord/message-variables"), () =>
      HttpResponse.json({
        variables: [{ name: "기수", kind: "COHORT", value_kind: "TEXT", description: "예: 3기" }],
        date_format_tokens: ["YYYY", "M", "D"],
        default_date_format: "M월 D일",
        max_user_variables: 20,
        message_limit: 2000,
        values: null,
      }),
    ),
    http.post(apiUrl("/api/v1/admin/discord/message-previews"), () =>
      HttpResponse.json({
        errors: [],
        body: "백엔드 12기 설문",
        length: 9,
        missing: [],
        too_long: false,
        mentions: { roles: [], channels: [], users: [], user_names: {} },
        warnings: [],
      }),
    ),
    http.post(apiUrl("/api/v1/admin/discord/bot-tasks"), async ({ request }) => {
      // 테스트 경계: 화면이 만든 등록 요청
      const body = (await request.json()) as BotTaskCreate;
      calls.push({ method: "POST", body });
      return HttpResponse.json(detail({ name: body.name }), { status: 201 });
    }),
    http.patch(apiUrl("/api/v1/admin/discord/bot-tasks/{task_id}"), async ({ request }) => {
      const body = (await request.json()) as BotTaskUpdate;
      calls.push({ method: "PATCH", body });
      return HttpResponse.json(task);
    }),
  );
  return calls;
}

const next = (sheet: HTMLElement) => within(sheet).getByRole("button", { name: /^다음/ });

describe("디스코드 › 봇 작업 등록·수정 위저드 (FD-4b)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-04T11:00:00+09:00"));
  });
  afterEach(() => vi.useRealTimers());

  it("역할부여: [작업 등록] → 종류 → 평일 09:30 (다음 실행) → 내용(이름 필수) → 대상 건너뛰기 → 확인 → 등록", async () => {
    const calls = mockApi();
    const { router } = await renderRoute(PATH);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("link", { name: "작업 등록" }));
    const sheet = await screen.findByRole("dialog", { name: "봇 작업 등록" });
    expect(within(sheet).getByRole("listitem", { current: "step" })).toHaveTextContent("종류");

    await user.click(next(sheet));
    expect(await within(sheet).findByText("작업 종류를 고르세요.")).toBeInTheDocument();
    await user.click(within(sheet).getByRole("radio", { name: /역할부여/ }));
    await user.click(next(sheet));

    await user.click(await within(sheet).findByRole("radio", { name: "평일" }));
    const time = within(sheet).getByLabelText("시각");
    await user.clear(time);
    await user.type(time, "09:30");
    const runs = within(sheet).getByRole("list", { name: "다음 실행" });
    expect(within(runs).getAllByRole("listitem")[0]).toHaveTextContent("2026. 12. 7. (월) 09:30");
    await user.click(next(sheet));

    await user.click(await within(sheet).findByRole("button", { name: /^다음/ }));
    expect(await within(sheet).findByText("이름을 입력하세요.")).toBeInTheDocument();
    await user.type(within(sheet).getByLabelText("이름"), "개강 역할부여");
    await user.type(within(sheet).getByLabelText("결과 채널"), "#봇-결과");
    await user.click(next(sheet));

    expect(await within(sheet).findByText(/지금 골라 두지 않아도 돼요/)).toBeInTheDocument();
    await user.click(next(sheet));

    expect(await within(sheet).findByText("평일 09:30")).toBeInTheDocument();
    await user.click(within(sheet).getByRole("button", { name: "등록" }));
    await waitFor(() =>
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({
        name: "개강 역할부여",
        description: null,
        task_type: "ROLE_AUTOMATION",
        target_type: "COHORT",
        schedule_type: "CRON",
        cron_expression: "30 9 * * 1-5",
        once_scheduled_at: null,
        is_active: true,
        send_immediately: false,
        result_channel_name: "봇-결과",
        targets: [],
      }),
    );
    await waitFor(() => expect(router.state.location.search).toEqual({ task: 7 }));
  });

  it("예약 메시지 1회 즉시 발송: 템플릿 본문·공통 값, 대상 기수가 없으면 막고 기수별 값과 함께 [등록하고 즉시 발송]", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?task=new&step=kind`);
    const sheet = await screen.findByRole("dialog", { name: "봇 작업 등록" });
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("radio", { name: /예약 메시지/ }));
    await user.click(next(sheet));

    await user.click(await within(sheet).findByRole("radio", { name: "1회" }));
    await user.click(within(sheet).getByRole("radio", { name: "즉시 발송" }));
    expect(within(sheet).queryByLabelText("날짜")).not.toBeInTheDocument();
    await user.click(next(sheet));

    await user.type(await within(sheet).findByLabelText("이름"), "설문 안내");
    await user.click(within(sheet).getByRole("combobox", { name: "템플릿" }));
    await user.click(await screen.findByRole("option", { name: /주간 설문 안내/ }));
    expect(within(sheet).getByRole("textbox", { name: "본문" })).toHaveValue("{기수} 설문: {설문}");
    await user.type(within(sheet).getByLabelText("보낼 채널"), "공지");
    await user.click(next(sheet));
    expect(await within(sheet).findByText("작업 공통 값을 입력하세요: 마감")).toBeInTheDocument();
    await user.type(within(sheet).getByRole("textbox", { name: "마감 값" }), "금요일");
    await user.click(next(sheet));

    await user.click(await within(sheet).findByRole("button", { name: /^다음/ }));
    expect(await within(sheet).findByText("즉시 발송하려면 대상 기수를 하나 이상 고르세요.")).toBeInTheDocument();
    await user.click(within(sheet).getByRole("button", { name: "대상 기수 추가" }));
    const popover = await screen.findByRole("dialog", { name: "기수 고르기" });
    await user.type(within(popover).getByLabelText("과정·기수 검색"), "백엔드 12");
    await user.click(within(popover).getByRole("button", { name: /백엔드 12기/ }));
    const target = await within(sheet).findByRole("listitem", { name: "백엔드 12기" });
    await user.type(within(target).getByRole("textbox", { name: "설문 값" }), "https://form/12");
    await user.click(next(sheet));

    await user.click(await within(sheet).findByRole("button", { name: "등록하고 즉시 발송" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")).toBeDefined());
    expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({
      task_type: "RESERVATION_MESSAGE",
      schedule_type: "ONCE",
      once_scheduled_at: null,
      send_immediately: true,
      template_id: "t1",
      message_body: "{기수} 설문: {설문}",
      target_channel_name: "공지",
      message_values: { 마감: "금요일" },
      send_stages: null,
      targets: [{ cohort_id: COHORT_ID, is_active: true, result_disabled: false, values: { 설문: "https://form/12" } }],
    });
  });

  it("수정: 종류 없이 일정부터, 고를 수 없는 일정은 그대로 두고 일정은 보내지 않는다 · 반복 메시지는 기수 단계", async () => {
    const task = detail({
      id: 2,
      name: "주간 만족도",
      task_type: "RESERVATION_MESSAGE",
      cron_expression: "0 9 1 * MON",
      message_body: "{기수} 만족도",
      target_channel_name: "공지",
      send_stages: ["IN_PROGRESS"],
    });
    const calls = mockApi({ task });
    await renderRoute(`${PATH}?task=2`);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("link", { name: "수정" }));
    const sheet = await screen.findByRole("dialog", { name: "주간 만족도 수정" });
    const steps = within(sheet).getByRole("list", { name: "단계" });
    expect(
      within(steps)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual(["1일정", "2내용", "3대상", "4확인"]);
    expect(within(sheet).getByText("반복 일정")).toBeInTheDocument();
    await user.click(next(sheet));

    const name = await within(sheet).findByLabelText("이름");
    await user.clear(name);
    await user.type(name, "주간 만족도 조사");
    await user.click(next(sheet));

    const stages = await within(sheet).findByRole("group", { name: "보낼 기수 단계" });
    expect(within(stages).getByRole("button", { name: "진행 중" })).toHaveAttribute("aria-pressed", "true");
    await user.click(within(stages).getByRole("button", { name: "진행 중" }));
    await user.click(next(sheet));
    expect(await within(sheet).findByText("보낼 기수 단계를 하나 이상 고르세요.")).toBeInTheDocument();
    await user.click(within(stages).getByRole("button", { name: "모집·베이스캠프" }));
    await user.click(next(sheet));

    await user.click(await within(sheet).findByRole("button", { name: "저장" }));
    await waitFor(() =>
      expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({
        name: "주간 만족도 조사",
        description: null,
        message_body: "{기수} 만족도",
        target_channel_name: "공지",
        message_values: null,
        send_stages: ["RECRUITING"],
        send_until: null,
      }),
    );
  });

  it("조회 권한만 있으면 [작업 등록]·[수정]이 없다", async () => {
    mockApi({ codes: ["discord.task.read"] });
    await renderRoute(`${PATH}?task=7`);
    await screen.findByRole("heading", { name: "새 작업" });
    expect(screen.queryByRole("link", { name: "작업 등록" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "수정" })).not.toBeInTheDocument();
  });
});
