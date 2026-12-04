import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { MessagePreviewRequest } from "./message-templates";
import { scheduleSummary, type BotTaskDetail, type BotTaskListItem, type Execution } from "./bot-tasks";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const COHORT = {
  id: "0b9e8c2a-2222-4c3d-8e9f-000000000012",
  bootcamp_id: "b1",
  bootcamp_name: "백엔드",
  cohort_number: 12,
};
const fmt = (at: string) => at;

describe("scheduleSummary", () => {
  const cron = (c: string) =>
    scheduleSummary({ schedule_type: "CRON", cron_expression: c, once_scheduled_at: null }, fmt);
  it("매일·평일·주말·매주 요일", () => {
    expect(cron("0 10 * * *")).toBe("매일 10:00");
    expect(cron("30 9 * * 1-5")).toBe("평일 09:30");
    expect(cron("0 10 * * SAT,SUN")).toBe("주말 10:00");
    expect(cron("0 18 * * FRI,MON,WED")).toBe("매주 월·수·금 18:00");
    expect(cron("0 9 * * 0")).toBe("매주 일 09:00");
    expect(cron("0 9,13 * * 1-5")).toBe("평일 09:00·13:00");
  });
  it("매월·매년·몇 분마다·매시", () => {
    expect(cron("0 9 1 * *")).toBe("매월 1일 09:00");
    expect(cron("0 9 1,15 * *")).toBe("매월 1·15일 09:00");
    expect(cron("0 9 2 3 *")).toBe("매년 3월 2일 09:00");
    expect(cron("*/10 * * * *")).toBe("10분마다");
    expect(cron("30 * * * *")).toBe("매시 30분");
    expect(cron("0 */3 * * *")).toBe("3시간마다 (00분)");
    expect(cron("0 9-18 * * 1-5")).toBe("평일 09~18시 매시 00분");
  });
  it("풀 수 없으면 '반복 일정' (cron 식을 보이지 않는다)", () => {
    expect(cron("0 9 1 * MON")).toBe("반복 일정");
    expect(cron("0 9 L * *")).toBe("반복 일정");
    expect(cron("bad")).toBe("반복 일정");
  });
  it("1회는 시각", () => {
    expect(
      scheduleSummary({ schedule_type: "ONCE", cron_expression: null, once_scheduled_at: "12/5 10:00" }, fmt),
    ).toBe("1회 · 12/5 10:00");
  });
});

function base(id: number, name: string, extra: Partial<BotTaskDetail> = {}): BotTaskDetail {
  return {
    id,
    name,
    description: null,
    task_type: "ROLE_AUTOMATION",
    target_type: "COHORT",
    schedule_type: "CRON",
    cron_expression: "0 10 * * *",
    once_scheduled_at: null,
    result_channel_name: "봇-결과",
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
    created_at: "2026-11-01T00:00:00Z",
    updated_at: "2026-11-02T00:00:00Z",
    targets: [],
    guild_target: null,
    executions: [],
    ...extra,
  };
}

function item(t: BotTaskDetail, extra: Partial<BotTaskListItem> = {}): BotTaskListItem {
  const { targets, executions: _executions, ...rest } = t;
  return {
    ...rest,
    guild_target: null,
    target_count: targets.length,
    active_target_count: targets.filter((x) => x.is_active).length,
    target_status_counts: { waiting: 0, in_progress: targets.length, ended: 0 },
    next_run_at: t.is_active && targets.length ? "2026-12-05T01:00:00Z" : null,
    ...extra,
  };
}

const ROLE = base(1, "개강 역할부여", {
  targets: [
    {
      id: 10,
      bot_task_id: 1,
      cohort: COHORT,
      is_active: true,
      message_values: null,
      target_channel_id: null,
      result_disabled: false,
      status: "IN_PROGRESS",
      next_send_at: "2026-12-05T01:00:00Z",
      last_execution: {
        id: "e1",
        status: "COMPLETED",
        scheduled_at: "2026-12-04T01:00:00Z",
        finished_at: null,
        created_at: "2026-12-04T01:00:00Z",
      },
      created_at: null,
      updated_at: null,
    },
  ],
});
const MESSAGE = base(2, "주간 만족도", {
  targets: [{ ...ROLE.targets[0]!, id: 11, bot_task_id: 2, message_values: { 설문: "https://form/12" } }],
  message_variables: [{ name: "설문", type: "URL", input: "COHORT", default: null }],
  task_type: "RESERVATION_MESSAGE",
  cron_expression: "0 18 * * FRI",
  result_channel_name: null,
  message_body: "**{기수}** 만족도 조사입니다. {설문}",
  target_channel_name: "공지",
  send_stages: ["IN_PROGRESS"],
  is_active: false,
});

const EXECUTION: Execution = {
  id: "e1",
  task: null,
  target_id: 10,
  cohort: COHORT,
  guild_id: null,
  execution_by: "USER",
  executed_by: { id: "u1", name: "김관리" },
  status: "FAILED",
  failure_reason: "BOT_NOT_IN_GUILD",
  failure_category: "GUILD",
  attempt: 1,
  progress: null,
  scheduled_at: "2026-12-04T01:00:00Z",
  dry_run: true,
  notify_nickname: false,
  message_body: null,
  result: null,
  error_message: null,
  started_at: null,
  finished_at: null,
  created_at: "2026-12-04T01:00:00Z",
};

function access(codes: string[]): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [] })),
    cohorts: [
      {
        id: COHORT.id,
        bootcamp_id: COHORT.bootcamp_id,
        bootcamp_name: COHORT.bootcamp_name,
        cohort_number: COHORT.cohort_number,
        start_date: "2026-11-01",
        end_date: "2027-04-30",
        status: "ONGOING",
      },
    ],
  };
}

function mockApi(codes = ["discord.task.read", "discord.task.manage"]) {
  const calls: { method: string; query?: string; body?: unknown }[] = [];
  const tasks = [ROLE, MESSAGE];
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(access(codes))),
    http.get(apiUrl("/api/v1/admin/discord/bot-tasks"), ({ request }) => {
      const url = new URL(request.url);
      calls.push({ method: "LIST", query: url.searchParams.toString() });
      const type = url.searchParams.get("task_type");
      const items = tasks.filter((t) => !type || t.task_type === type).map((t) => item(t));
      return HttpResponse.json({
        items,
        total: items.length,
        limit: 50,
        offset: 0,
        counts: { ROLE_AUTOMATION: 1, RESERVATION_MESSAGE: 1, ALUMNI: 0 },
      });
    }),
    http.get(apiUrl("/api/v1/admin/discord/bot-tasks/{task_id}"), ({ params }) => {
      const t = tasks.find((x) => String(x.id) === params.task_id);
      return t
        ? HttpResponse.json(t)
        : HttpResponse.json({ error: { code: "bot_task_not_found", message: "없음" } }, { status: 404 });
    }),
    http.get(apiUrl("/api/v1/admin/discord/bot-tasks/{task_id}/next-runs"), () =>
      HttpResponse.json({ items: ["2026-12-05T01:00:00Z", "2026-12-06T01:00:00Z"] }),
    ),
    http.get(apiUrl("/api/v1/admin/discord/executions"), ({ request }) => {
      calls.push({ method: "EXECUTIONS", query: new URL(request.url).searchParams.toString() });
      return HttpResponse.json({ items: [EXECUTION], total: 1, limit: 20, offset: 0 });
    }),
    http.get(apiUrl("/api/v1/admin/discord/executions/status-counts"), () =>
      HttpResponse.json({ total: 1, pending: 0, in_progress: 0, completed: 0, failed: 1, canceled: 0 }),
    ),
    http.get(apiUrl("/api/v1/admin/discord/message-variables"), () =>
      HttpResponse.json({
        variables: [
          { name: "기수", kind: "COHORT", value_kind: "TEXT", description: "예: 3기" },
          { name: "발송일", kind: "SEND_TIME", value_kind: "DATE", description: "예: 10월 23일" },
        ],
        date_format_tokens: ["YYYY", "M", "D"],
        default_date_format: "M월 D일",
        max_user_variables: 20,
        message_limit: 2000,
        values: null,
      }),
    ),
    http.post(apiUrl("/api/v1/admin/discord/message-previews"), async ({ request }) => {
      // 테스트 경계: 요청 본문은 화면이 만든 미리보기 요청이다
      const body = (await request.json()) as MessagePreviewRequest;
      calls.push({ method: "PREVIEW", body });
      const text = `**백엔드 12기** 만족도 조사입니다. ${body.target_values?.["설문"] ?? "{설문}"}`;
      return HttpResponse.json({
        errors: [],
        body: text,
        length: text.length,
        missing: [],
        too_long: false,
        mentions: { roles: [], channels: [], users: [], user_names: {} },
        warnings: [],
      });
    }),
    http.patch(apiUrl("/api/v1/admin/discord/bot-tasks/{task_id}"), async ({ request }) => {
      const body = await request.json();
      calls.push({ method: "PATCH", body });
      return HttpResponse.json({ ...ROLE, is_active: false });
    }),
    http.delete(apiUrl("/api/v1/admin/discord/bot-tasks/{task_id}"), () =>
      HttpResponse.json(
        { error: { code: "bot_task_execution_running", message: "대기·진행 중인 실행이 있어 삭제할 수 없습니다." } },
        { status: 409 },
      ),
    ),
  );
  return calls;
}

const PATH = "/admin/discord/tasks";

describe("디스코드 › 봇 작업 (FD-4a)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  it("종류 탭 건수와 표: 일정 요약·대상·대상 상태·다음 실행, 탭을 고르면 종류로 요청", async () => {
    const calls = mockApi();
    await renderRoute(PATH);
    const table = await screen.findByRole("table", { name: "봇 작업" });
    expect(screen.getByRole("link", { name: "전체 2" })).toHaveAttribute("aria-current", "page");
    const role = within(table).getByRole("row", { name: "개강 역할부여" });
    expect(role).toHaveTextContent("매일 10:00");
    expect(role).toHaveTextContent("1 / 1개 기수");
    expect(role).toHaveTextContent("진행 1");
    expect(role).toHaveTextContent("12.05 10:00");
    const message = within(table).getByRole("row", { name: "주간 만족도" });
    expect(message).toHaveTextContent("꺼짐");
    expect(message).toHaveTextContent("매주 금 18:00");
    expect(message).toHaveTextContent("없음");

    await userEvent.setup().click(screen.getByRole("link", { name: "예약 메시지 1" }));
    await waitFor(() => expect(calls.at(-1)?.query).toContain("task_type=RESERVATION_MESSAGE"));
  });

  it("패널: 정보(일정·다음 실행) → 대상 카드 → 실행 이력", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?task=1`);
    const user = userEvent.setup();
    const runs = await screen.findByRole("list", { name: "다음 실행" });
    expect(within(runs).getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByText("#봇-결과")).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "대상 1" }));
    const card = await screen.findByRole("listitem", { name: "백엔드 12기" });
    expect(card).toHaveTextContent("진행 중");
    expect(card).toHaveTextContent("완료");

    await user.click(screen.getByRole("link", { name: "실행 이력" }));
    const list = await screen.findByRole("list", { name: "실행 이력" });
    expect(list).toHaveTextContent("dry run");
    expect(list).toHaveTextContent("서버");
    expect(list).toHaveTextContent("수동 · 김관리");
    expect(calls.find((c) => c.method === "EXECUTIONS")?.query).toContain("bot_task_id=1");
  });

  it("메시지 작업 정보: 채널·보내는 단계, 본문은 대상 기수·저장된 기수 값으로 디스코드 미리보기 → [원문]", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?task=2`);
    expect(await screen.findByText("#공지")).toBeInTheDocument();
    expect(screen.getByText("진행 중")).toBeInTheDocument();
    expect(await screen.findByText("https://form/12", { exact: false })).toBeInTheDocument();
    // 발송 시점은 처음엔 다음 실행
    const lastPreview = () => calls.filter((c) => c.method === "PREVIEW").at(-1)?.body as MessagePreviewRequest;
    await waitFor(() => expect(lastPreview().at).toBe("2026-12-05T10:00:00+09:00"));
    // {기수}·기수별 값만 쓰므로 기수만 고르고 발송 시점은 숨긴다
    expect(screen.getByRole("button", { name: "미리볼 기수" })).toBeInTheDocument();
    expect(screen.queryByLabelText("발송 날짜")).not.toBeInTheDocument();
    const preview = calls.filter((c) => c.method === "PREVIEW").at(-1)?.body as MessagePreviewRequest;
    expect(preview.cohort_id).toBe(COHORT.id);
    expect(preview.target_values).toEqual({ 설문: "https://form/12" });

    await userEvent.setup().click(screen.getByRole("radio", { name: "원문" }));
    expect(await screen.findByText("만족도 조사입니다.", { exact: false })).toBeInTheDocument();
  });

  it("켜기/끄기는 PATCH is_active, 실행 중이면 삭제 409 문구", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?task=1`);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("switch", { name: "작업 켜기" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ is_active: false }));
    await user.click(screen.getByRole("button", { name: "삭제" }));
    const dialog = await screen.findByRole("dialog", { name: "작업을 삭제할까요?" });
    await user.click(within(dialog).getByRole("button", { name: "삭제" }));
    expect(await within(dialog).findByText("대기·진행 중인 실행이 있어 삭제할 수 없습니다.")).toBeInTheDocument();
  });

  it("조회 권한만 있으면 켜기/끄기·삭제가 없다", async () => {
    mockApi(["discord.task.read"]);
    await renderRoute(`${PATH}?task=1`);
    await screen.findByRole("list", { name: "다음 실행" });
    expect(screen.queryByRole("switch", { name: "작업 켜기" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "삭제" })).not.toBeInTheDocument();
  });
});
