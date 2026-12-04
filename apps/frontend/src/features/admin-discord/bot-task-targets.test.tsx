import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import { progressText, resultLines } from "./bot-task-targets";
import { memberGroups } from "./executions";
import type { BotTaskDetail, Execution, TaskTarget } from "./bot-tasks";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const C12 = {
  id: "0b9e8c2a-2222-4c3d-8e9f-000000000012",
  bootcamp_id: "b1",
  bootcamp_name: "백엔드",
  cohort_number: 12,
};
const C13 = {
  id: "0b9e8c2a-2222-4c3d-8e9f-000000000013",
  bootcamp_id: "b1",
  bootcamp_name: "백엔드",
  cohort_number: 13,
};

function target(id: number, taskId: number, extra: Partial<TaskTarget> = {}): TaskTarget {
  return {
    id,
    bot_task_id: taskId,
    cohort: C12,
    is_active: true,
    message_values: null,
    target_channel_id: null,
    result_disabled: false,
    status: "IN_PROGRESS",
    next_send_at: "2026-12-05T01:00:00Z",
    last_execution: null,
    created_at: null,
    updated_at: null,
    ...extra,
  };
}

function task(id: number, extra: Partial<BotTaskDetail>): BotTaskDetail {
  return {
    id,
    name: "작업",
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
    created_at: null,
    updated_at: null,
    targets: [],
    guild_target: null,
    executions: [],
    ...extra,
  };
}

const ROLE = task(1, {
  name: "개강 역할부여",
  targets: [target(10, 1, { is_active: false }), target(12, 1, { cohort: C13 })],
});
const MESSAGE = task(2, {
  name: "주간 만족도",
  task_type: "RESERVATION_MESSAGE",
  result_channel_name: null,
  message_body: "{설문}",
  target_channel_name: "공지",
  message_variables: [{ name: "설문", type: "URL", input: "COHORT", default: null }],
  send_stages: ["IN_PROGRESS"],
  targets: [target(11, 2, { message_values: { 설문: "https://form/12" } })],
});

function execution(extra: Partial<Execution>): Execution {
  return {
    id: "run-1",
    task: null,
    target_id: 10,
    cohort: C12,
    guild_id: null,
    execution_by: "USER",
    executed_by: { id: "u1", name: "김관리" },
    status: "PENDING",
    failure_reason: null,
    failure_category: null,
    attempt: 1,
    progress: null,
    scheduled_at: null,
    dry_run: true,
    notify_nickname: false,
    message_body: null,
    result: null,
    error_message: null,
    started_at: null,
    finished_at: null,
    created_at: "2026-12-04T01:00:00Z",
    ...extra,
  };
}

function access(codes: string[]): StaffAccess {
  const cohort = (c: typeof C12) => ({
    ...c,
    start_date: "2026-11-01",
    end_date: "2027-04-30",
    status: "ONGOING" as const,
  });
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [] })),
    cohorts: [cohort(C12), cohort(C13)],
  };
}

function mockApi(codes = ["discord.task.read", "discord.task.manage", "discord.guild.read"]) {
  const calls: { method: string; path?: string; body?: unknown }[] = [];
  let polls = 0;
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(access(codes))),
    http.get(apiUrl("/api/v1/admin/discord/bot-tasks/{task_id}"), ({ params }) =>
      HttpResponse.json([ROLE, MESSAGE].find((t) => String(t.id) === params.task_id)),
    ),
    http.get(apiUrl("/api/v1/admin/discord/bot-tasks/{task_id}/next-runs"), () => HttpResponse.json({ items: [] })),
    http.get(apiUrl("/api/v1/admin/discord/bot-tasks"), () =>
      HttpResponse.json({
        items: [],
        total: 0,
        limit: 50,
        offset: 0,
        counts: { ROLE_AUTOMATION: 0, RESERVATION_MESSAGE: 0, ALUMNI: 0 },
      }),
    ),
    http.get(apiUrl("/api/v1/admin/discord/guilds"), () =>
      HttpResponse.json({
        items: [
          {
            id: "g12",
            name: "백엔드 12기 서버",
            icon_url: null,
            approximate_member_count: null,
            approximate_presence_count: null,
            guild_type: "COHORT",
            cohort: C12,
          },
        ],
      }),
    ),
    http.get(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/channels"), () =>
      HttpResponse.json({
        uncategorized: [],
        categories: [
          {
            id: "cat",
            type: "CATEGORY",
            name: "안내",
            position: 0,
            parent_id: null,
            topic: null,
            role_overwrites: [],
            has_other_overwrites: false,
            channels: [
              {
                id: "ch1",
                type: "TEXT",
                name: "설문-안내",
                position: 0,
                parent_id: "cat",
                topic: null,
                role_overwrites: [],
                has_other_overwrites: false,
              },
              {
                id: "v1",
                type: "VOICE",
                name: "음성",
                position: 1,
                parent_id: "cat",
                topic: null,
                role_overwrites: [],
                has_other_overwrites: false,
              },
            ],
          },
        ],
      }),
    ),
    http.put(apiUrl("/api/v1/admin/discord/bot-tasks/{task_id}/cohorts/{cohort_id}"), async ({ request, params }) => {
      calls.push({ method: "PUT", path: String(params.cohort_id), body: await request.json() });
      return HttpResponse.json(target(11, 2));
    }),
    http.delete(apiUrl("/api/v1/admin/discord/bot-tasks/{task_id}/cohorts/{cohort_id}"), () =>
      HttpResponse.json(
        { error: { code: "bot_task_execution_running", message: "대기·진행 중인 실행이 있습니다." } },
        { status: 409 },
      ),
    ),
    http.post(
      apiUrl("/api/v1/admin/discord/bot-tasks/{task_id}/cohorts/{cohort_id}/executions"),
      async ({ request }) => {
        calls.push({ method: "RUN", body: await request.json() });
        return HttpResponse.json(execution({}), { status: 202 });
      },
    ),
    http.get(apiUrl("/api/v1/admin/discord/executions"), ({ request }) => {
      const q = new URL(request.url).searchParams;
      calls.push({ method: "HISTORY", path: q.toString() });
      const items = [
        execution({
          id: "h1",
          status: "COMPLETED",
          execution_by: "AUTO",
          executed_by: null,
          dry_run: false,
          scheduled_at: "2026-12-03T01:00:00Z",
          started_at: "2026-12-03T01:00:05Z",
          finished_at: "2026-12-03T01:01:00Z",
          result: {
            target_count: 5,
            granted_count: 3,
            unmatched_count: 2,
            members: { unmatched: [{ user_id: "1", name: "홍길동" }], invalid_nickname: [] },
            members_truncated: { unmatched: 1 },
          },
        }),
        execution({ id: "h2", status: "PENDING", scheduled_at: "2026-12-04T01:00:00Z" }),
      ].filter((e) => !q.get("status") || e.status === q.get("status"));
      return HttpResponse.json({ items, total: items.length, limit: 20, offset: 0 });
    }),
    http.get(apiUrl("/api/v1/admin/discord/executions/status-counts"), () =>
      HttpResponse.json({ total: 2, pending: 1, in_progress: 0, completed: 1, failed: 0, canceled: 0 }),
    ),
    http.post(apiUrl("/api/v1/admin/discord/executions/{execution_id}/cancel"), ({ params }) => {
      calls.push({ method: "CANCEL", path: String(params.execution_id) });
      return HttpResponse.json(
        { error: { code: "execution_not_cancelable", message: "대기 중인 실행만 취소할 수 있습니다." } },
        { status: 409 },
      );
    }),
    http.get(apiUrl("/api/v1/admin/discord/executions/{execution_id}"), () => {
      polls += 1;
      return HttpResponse.json(
        polls === 1
          ? execution({
              status: "IN_PROGRESS",
              progress: { stage: "APPLY_ROLES", done: 3, total: 10, updated_at: null },
            })
          : execution({
              status: "COMPLETED",
              result: { target_count: 10, matched_count: 9, granted_count: 9, unmatched_count: 1, dm_sent: 0 },
            }),
      );
    }),
  );
  return calls;
}

const PATH = "/admin/discord/tasks";

describe("디스코드 › 봇 작업 대상·수동 실행 (FD-4c)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  it("진행 단계·결과 요약 문구", () => {
    expect(progressText({ stage: "APPLY_ROLES", done: 3, total: 10 })).toBe("역할 바꾸는 중 3/10");
    expect(progressText({ stage: "SENDING", done: null, total: null })).toBe("보내는 중");
    expect(resultLines({ result: { message_id: "m", channel_created: false } })).toEqual([
      ["결과", "메시지를 보냈어요"],
    ]);
    expect(resultLines({ result: { skipped: "out_of_period" } })[0]?.[1]).toContain("건너뛰었어요");
    expect(resultLines({ result: { target_count: 3, granted_count: 2 } })).toEqual([
      ["대상", "3명"],
      ["역할 부여", "2명"],
    ]);
  });

  it("카드 켜기 스위치는 바로 저장, [수정]에서 기수별 값·서버 텍스트 채널을 골라 저장", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?task=2&tab=targets`);
    const user = userEvent.setup();
    const card = await screen.findByRole("listitem", { name: "백엔드 12기" });
    expect(card).toHaveTextContent("작업 채널 이름 따름 (#공지)");

    await user.click(within(card).getByRole("switch", { name: "백엔드 12기 켜기" }));
    await waitFor(() => expect(calls.at(-1)?.body).toEqual({ is_active: false }));

    await user.click(within(card).getByRole("button", { name: "수정" }));
    const form = within(card).getByRole("form", { name: "백엔드 12기 대상 수정" });
    const value = within(form).getByRole("textbox", { name: "설문 값" });
    await user.clear(value);
    await user.type(value, "https://form/new");
    await user.click(within(form).getByRole("combobox", { name: "보낼 채널" }));
    // 음성 채널은 고를 수 없다
    expect(screen.queryByRole("option", { name: "# 음성" })).not.toBeInTheDocument();
    await user.click(await screen.findByRole("option", { name: "# 설문-안내" }));
    await user.click(within(form).getByRole("button", { name: "저장" }));
    await waitFor(() =>
      expect(calls.at(-1)).toEqual({
        method: "PUT",
        path: C12.id,
        body: { is_active: true, channel_id: "ch1", values: { 설문: "https://form/new" } },
      }),
    );
  });

  it("점선 카드에서 기수를 고르면 새 카드 편집, 기수별 값이 없으면 저장하지 않는다", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?task=2&tab=targets`);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "대상 기수 추가" }));
    const popover = await screen.findByRole("dialog", { name: "기수 고르기" });
    // 이미 대상인 12기는 목록에 없다
    expect(within(popover).queryByRole("button", { name: /백엔드 12기/ })).not.toBeInTheDocument();
    await user.click(within(popover).getByRole("button", { name: /백엔드 13기/ }));
    const card = await screen.findByRole("listitem", { name: "백엔드 13기" });
    expect(card).toHaveTextContent("새 대상");
    await user.click(within(card).getByRole("button", { name: "대상에 더하기" }));
    expect(await within(card).findByText("기수별 값을 입력하세요: 설문")).toBeInTheDocument();
    await user.type(within(card).getByRole("textbox", { name: "설문 값" }), "https://form/13");
    await user.click(within(card).getByRole("button", { name: "대상에 더하기" }));
    await waitFor(() =>
      expect(calls.at(-1)).toEqual({
        method: "PUT",
        path: C13.id,
        body: { is_active: true, channel_id: null, values: { 설문: "https://form/13" } },
      }),
    );
  });

  it("역할부여 결과 채널: 결과 남기기를 끄면 채널 칸이 사라지고 result_disabled로 저장", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?task=1&tab=targets`);
    const user = userEvent.setup();
    const card = await screen.findByRole("listitem", { name: "백엔드 12기" });
    expect(card).toHaveTextContent("작업 채널 이름 따름 (#봇-결과)");
    await user.click(within(card).getByRole("button", { name: "수정" }));
    await user.click(within(card).getByRole("switch", { name: "결과 남기기" }));
    expect(within(card).queryByRole("combobox", { name: "결과 채널" })).not.toBeInTheDocument();
    await user.click(within(card).getByRole("button", { name: "저장" }));
    await waitFor(() =>
      expect(calls.at(-1)?.body).toEqual({ is_active: false, channel_id: null, result_disabled: true }),
    );
  });

  it("꺼진 대상도 [실행]: dry run → 같은 창에서 진행 단계 → 끝나면 결과 요약", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?task=1&tab=targets`);
    const user = userEvent.setup();
    const card = await screen.findByRole("listitem", { name: "백엔드 12기" });
    await user.click(within(card).getByRole("button", { name: "실행" }));
    const dialog = await screen.findByRole("dialog", { name: "백엔드 12기 실행" });
    expect(dialog).toHaveTextContent("정기 실행은 하지 않고 이번에만 실행해요.");
    await user.click(within(dialog).getByRole("checkbox", { name: /^dry run/ }));
    expect(within(dialog).getByRole("checkbox", { name: /닉네임 안내 DM/ })).toBeDisabled();
    await user.click(within(dialog).getByRole("button", { name: "dry run 실행" }));
    await waitFor(() =>
      expect(calls.at(-1)).toEqual({ method: "RUN", body: { dry_run: true, notify_nickname: false } }),
    );
    expect(await within(dialog).findByText("역할 바꾸는 중 3/10")).toBeInTheDocument();
    expect(await within(dialog).findByText("실행이 끝났어요.", {}, { timeout: 5000 })).toBeInTheDocument();
    const summary = within(dialog).getByLabelText("실행 결과");
    expect(summary).toHaveTextContent("역할 부여9명");
    expect(summary).toHaveTextContent("매칭 안 됨1명");
  });

  it("⋯ 대상에서 빼기: 실행 중이면 409 문구", async () => {
    mockApi();
    await renderRoute(`${PATH}?task=1&tab=targets`);
    const user = userEvent.setup();
    const card = await screen.findByRole("listitem", { name: "백엔드 12기" });
    await user.click(within(card).getByRole("button", { name: "백엔드 12기 더보기" }));
    await user.click(await screen.findByRole("menuitem", { name: "대상에서 빼기" }));
    const dialog = await screen.findByRole("dialog", { name: "대상에서 뺄까요?" });
    await user.click(within(dialog).getByRole("button", { name: "빼기" }));
    expect(await within(dialog).findByText("대기·진행 중인 실행이 있습니다.")).toBeInTheDocument();
  });

  it("조회 권한만 있으면 추가·켜기·수정·실행이 없다", async () => {
    mockApi(["discord.task.read"]);
    await renderRoute(`${PATH}?task=2&tab=targets`);
    const card = await screen.findByRole("listitem", { name: "백엔드 12기" });
    expect(screen.queryByText("대상 기수 추가")).not.toBeInTheDocument();
    expect(within(card).queryByRole("switch")).not.toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: "수정" })).not.toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: "실행" })).not.toBeInTheDocument();
  });
  it("실패 멤버 이유별 묶음", () => {
    expect(
      memberGroups({
        members: { grant_failed: [], unmatched: [{ user_id: "1", name: "", reason: "명단 없음" }] },
        members_truncated: { unmatched: 4 },
      }),
    ).toEqual([
      { key: "unmatched", label: "명단과 맞지 않음", members: [{ name: "1", reason: "명단 없음" }], more: 4 },
    ]);
    expect(memberGroups(null)).toEqual([]);
  });

  it("실행 이력 탭: 상태 건수·상태/기수로 거르기, 행을 펼치면 결과·실패 멤버, 대기 중이면 [실행 취소]", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?task=1&tab=executions`);
    const user = userEvent.setup();
    const list = await screen.findByRole("list", { name: "실행 이력" });
    expect(screen.getByRole("radio", { name: "대기 1" })).toBeInTheDocument();
    expect(calls.find((c) => c.method === "HISTORY")?.path).toContain("bot_task_id=1");

    const rows = within(list).getAllByRole("button", { expanded: false });
    await user.click(rows[0]!);
    const detail = await within(list).findByRole("region", { name: "실행 상세" });
    expect(detail).toHaveTextContent("정기 실행");
    expect(within(detail).getByRole("region", { name: "명단과 맞지 않음" })).toHaveTextContent("명단과 맞지 않음 2명");
    expect(detail).toHaveTextContent("홍길동");
    expect(detail).toHaveTextContent("외 1명");
    expect(within(detail).queryByRole("button", { name: "실행 취소" })).not.toBeInTheDocument();

    await user.click(rows[1]!);
    const pending = await within(list).findByRole("region", { name: "실행 상세" });
    await user.click(within(pending).getByRole("button", { name: "실행 취소" }));
    expect(await within(pending).findByText("대기 중인 실행만 취소할 수 있습니다.")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "CANCEL")?.path).toBe("h2");

    await user.click(screen.getByRole("radio", { name: "완료 1" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "HISTORY").at(-1)?.path).toContain("status=COMPLETED"));
    await user.click(screen.getByRole("combobox", { name: "기수" }));
    await user.click(await screen.findByRole("option", { name: "백엔드 13기" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.method === "HISTORY").at(-1)?.path).toContain(`cohort_id=${C13.id}`),
    );
  });
});
