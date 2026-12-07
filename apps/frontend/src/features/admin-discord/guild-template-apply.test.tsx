import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { DiscordGuild } from "./api";
import {
  applyBody,
  emptyInputs,
  inputProblems,
  type ApplyRequest,
  type PlanItem,
  type TemplateApplication,
  type TemplateApplicationDetail,
  type TemplatePlan,
} from "./guild-template-apply";
import type { GuildTemplate } from "./guild-templates";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const BOOTCAMP = "0b9e8c2a-1111-4c3d-8e9f-000000000001";
const COHORT = "0b9e8c2a-2222-4c3d-8e9f-000000000012";
const T_COURSE = "0b9e8c2a-3333-4c3d-8e9f-000000000002";
const T_PLAIN = "0b9e8c2a-3333-4c3d-8e9f-000000000003";
const APP = "0b9e8c2a-4444-4c3d-8e9f-000000000001";

const BE12: DiscordGuild = {
  id: "1001",
  name: "백엔드 12기 서버",
  icon_url: null,
  approximate_member_count: 100,
  approximate_presence_count: 10,
  guild_type: "COHORT",
  cohort: { id: COHORT, bootcamp_id: BOOTCAMP, bootcamp_name: "백엔드", cohort_number: 12 },
};
const ALUMNI: DiscordGuild = { ...BE12, id: "1002", name: "OZ.NEXT", guild_type: "ALUMNI", cohort: null };

function template(id: string, name: string, content: Partial<GuildTemplate["content"]> = {}): GuildTemplate {
  return {
    id,
    bootcamp_id: BOOTCAMP,
    bootcamp_name: "백엔드",
    name,
    description: null,
    counts: { roles: 2, categories: 1, channels: 3, repeat_sets: (content.repeat_sets ?? []).length },
    applied_cohort_count: 0,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    content: {
      variables: [],
      repeat_sets: [],
      roles: [],
      everyone_permissions: null,
      categories: [],
      channels: [],
      ...content,
    },
  };
}

const COURSE = template(T_COURSE, "백엔드 기수 서버", {
  variables: [
    { name: "트랙", default: null },
    { name: "담당", default: "운영팀" },
  ],
  repeat_sets: [
    { key: "team", label: "팀", kind: "RANGE", default_start: 1, default_end: 3 },
    { key: "study", label: "스터디", kind: "LIST", default_start: 1, default_end: 1, default_values: [] },
  ],
  roles: [
    {
      key: "team",
      name: "{기수} {팀 번호}팀",
      color: null,
      hoist: false,
      mentionable: false,
      permissions: [],
      range_repeat: "team",
    },
  ],
  categories: [
    {
      key: "study",
      name: "{스터디} 스터디",
      list_repeat: "study",
      overwrites: [],
      channels: [{ type: "TEXT", name: "{스터디}-{트랙}", sync_permissions: true, overwrites: [] }],
    },
  ],
});
const PLAIN = template(T_PLAIN, "최소 구성");

function item(id: string, extra: Partial<PlanItem>): PlanItem {
  return {
    id,
    kind: "ROLE",
    name: id,
    parent: null,
    channel_type: null,
    repeat_label: null,
    action: "CREATE",
    changes: [],
    reason: null,
    color: null,
    hoist: null,
    mentionable: null,
    permissions: null,
    topic: null,
    overwrites: null,
    ...extra,
  };
}

const ITEMS: PlanItem[] = [
  item("role:staff", { name: "12기 운영진", action: "UPDATE", changes: ["색", "권한"] }),
  item("role:student", { name: "12기 수강생", action: "UNCHANGED" }),
  item("role:team:1", { name: "1팀", repeat_label: "팀" }),
  item("category:notice", { kind: "CATEGORY", name: "공지", action: "CONFLICT", reason: "같은 이름이 여러 개" }),
  item("channel:notice:1", { kind: "CHANNEL", name: "공지사항", parent: "공지", channel_type: "TEXT" }),
];
const PLAN: TemplatePlan = {
  template_id: T_COURSE,
  guild_id: "1001",
  summary: { create: 2, update: 1, unchanged: 1, conflict: 1, skip: 0 },
  items: ITEMS,
};

function application(extra: Partial<TemplateApplication> = {}): TemplateApplication {
  return {
    id: APP,
    template_id: T_COURSE,
    template_name: "백엔드 기수 서버",
    cohort_id: COHORT,
    guild_id: "1001",
    requested_by: { id: "u1", name: "김관리" },
    status: "SUCCEEDED",
    summary: PLAN.summary,
    progress: { done: 4, total: 4 },
    failed: 0,
    error_message: null,
    created_at: "2026-12-07T01:00:00Z",
    started_at: "2026-12-07T01:00:01Z",
    finished_at: "2026-12-07T01:00:20Z",
    ...extra,
  };
}

function detail(extra: Partial<TemplateApplication> = {}): TemplateApplicationDetail {
  return {
    ...application(extra),
    inputs: { template_id: T_COURSE, variables: { 트랙: "AI" }, repeats: { team: { start: 1, end: 2 } } },
    items: ITEMS.map((i) => ({
      ...i,
      status: i.action === "CONFLICT" ? "SKIPPED" : i.id === "channel:notice:1" ? "FAILED" : "SUCCEEDED",
      error: i.id === "channel:notice:1" ? "권한이 없습니다." : null,
    })),
  };
}

function access(codes: string[]): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [] })),
    cohorts: [],
  };
}

const MANAGE = ["discord.guild.read", "discord.guild_template.read", "discord.guild_template.manage"];

function mockApi({
  codes = MANAGE,
  history = [] as TemplateApplication[],
  planError,
  applied = detail({ status: "IN_PROGRESS", progress: { done: 2, total: 4 }, finished_at: null }),
}: {
  codes?: string[];
  history?: TemplateApplication[];
  planError?: { code: string; message: string; status: number };
  applied?: TemplateApplicationDetail;
} = {}) {
  const calls: { method: string; body: ApplyRequest }[] = [];
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(access(codes))),
    http.get(apiUrl("/api/v1/admin/discord/guilds"), () => HttpResponse.json({ items: [BE12, ALUMNI] })),
    http.get(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/bot-health"), () =>
      HttpResponse.json({
        guild_id: "1001",
        healthy: true,
        permissions: [],
        bot_top_role: null,
        role_checks: [],
        channel_checks: [],
      }),
    ),
    http.get(apiUrl("/api/v1/admin/discord/cohorts/{cohort_id}/guild-templates"), () =>
      HttpResponse.json({ items: [COURSE, PLAIN] }),
    ),
    http.get(apiUrl("/api/v1/admin/discord/guild-templates/{template_id}"), () => HttpResponse.json(COURSE)),
    http.post(apiUrl("/api/v1/admin/discord/cohorts/{cohort_id}/guild-template-plans"), async ({ request }) => {
      calls.push({ method: "PLAN", body: (await request.json()) as ApplyRequest });
      if (planError)
        return HttpResponse.json(
          { error: { code: planError.code, message: planError.message } },
          { status: planError.status },
        );
      return HttpResponse.json(PLAN);
    }),
    http.post(apiUrl("/api/v1/admin/discord/cohorts/{cohort_id}/guild-template-applications"), async ({ request }) => {
      calls.push({ method: "APPLY", body: (await request.json()) as ApplyRequest });
      return HttpResponse.json(application({ status: "PENDING" }), { status: 202 });
    }),
    http.get(apiUrl("/api/v1/admin/discord/cohorts/{cohort_id}/guild-template-applications"), ({ request }) => {
      const q = new URL(request.url).searchParams;
      const limit = Number(q.get("limit"));
      const offset = Number(q.get("offset"));
      return HttpResponse.json({ items: history.slice(offset, offset + limit), total: history.length, limit, offset });
    }),
    http.get(apiUrl("/api/v1/admin/discord/guild-template-applications/{application_id}"), () =>
      HttpResponse.json(applied),
    ),
  );
  return calls;
}

const TAB = `/admin/discord/guilds?guild=%221001%22&tab=templates`;

describe("서버 템플릿 적용 입력 (FD-6c-1)", () => {
  it("처음 값은 기본값·기본 범위·빈 값 하나, 빈 값은 화면에서 먼저 알린다 (G32)", () => {
    const inputs = emptyInputs(COURSE);
    expect(inputs.variables).toEqual({ 트랙: "", 담당: "운영팀" });
    expect(inputs.repeats.team).toEqual({ start: 1, end: 3, values: [] });
    expect(inputs.repeats.study).toEqual({ start: 1, end: 1, values: [""] });
    expect(inputProblems(COURSE, inputs)).toEqual(["'트랙' 값을 입력하세요.", "'스터디' 1번째 값을 입력하세요."]);
    inputs.repeats.team = { start: 5, end: 2, values: [] };
    expect(inputProblems(COURSE, inputs)).toContain("'팀' 번호는 1~999 안에서 시작 ≤ 끝이에요.");
    inputs.repeats.team = { start: 1, end: 21, values: [] };
    expect(inputProblems(COURSE, inputs)).toContain("'팀'은 20개까지예요.");
    inputs.repeats.study = { start: 1, end: 1, values: ["CS", "CS"] };
    expect(inputProblems(COURSE, inputs)).toContain("'스터디' 값 'CS'이 겹쳐요.");
  });

  it("요청 본문은 값의 앞뒤 공백을 지우고 숫자 범위는 시작 ~ 끝, 값 목록은 값으로 보낸다", () => {
    const inputs = emptyInputs(COURSE);
    inputs.variables["트랙"] = " AI ";
    inputs.repeats.study = { start: 1, end: 1, values: [" 알고리즘 "] };
    expect(applyBody(COURSE, inputs)).toEqual({
      template_id: T_COURSE,
      variables: { 트랙: "AI", 담당: "운영팀" },
      repeats: { team: { start: 1, end: 3 }, study: { values: ["알고리즘"] } },
    });
  });
});

describe("디스코드 › 서버 › 템플릿 탭 (FD-6c-1)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  it("기수 서버에만 템플릿 탭이 있다", async () => {
    mockApi();
    await renderRoute(`/admin/discord/guilds?guild=%221002%22`);
    const nav = await screen.findByRole("navigation", { name: "서버 패널" });
    expect(within(nav).queryByRole("link", { name: "템플릿" })).not.toBeInTheDocument();

    await renderRoute(`/admin/discord/guilds?guild=%221001%22`);
    const nav2 = await screen.findByRole("navigation", { name: "서버 패널" });
    expect(await within(nav2).findByRole("link", { name: "템플릿" })).toBeInTheDocument();
  });

  it("조회 권한만 있으면 [템플릿 적용]이 없다", async () => {
    mockApi({ codes: ["discord.guild.read", "discord.guild_template.read"] });
    await renderRoute(TAB);
    expect(await screen.findByText("이 기수에 템플릿을 적용할 권한이 없어요.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "템플릿 적용" })).not.toBeInTheDocument();
    expect(await screen.findByText("아직 적용한 템플릿이 없어요.")).toBeInTheDocument();
  });

  it("템플릿 → 값 입력 → 미리보기 → [적용] 확인 창 → 진행 상세", async () => {
    const calls = mockApi();
    const user = userEvent.setup();
    await renderRoute(TAB);
    await user.click(await screen.findByRole("button", { name: "템플릿 적용" }));

    // 템플릿을 고르지 않으면 넘어가지 않는다
    await user.click(await screen.findByRole("button", { name: "다음 · 값 입력" }));
    expect(await screen.findByText("적용할 템플릿을 고르세요.")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: /백엔드 기수 서버/ }));
    await user.click(screen.getByRole("button", { name: "다음 · 값 입력" }));

    // 값 입력: 빈 값은 먼저 알린다
    await user.click(await screen.findByRole("button", { name: "다음 · 미리보기" }));
    expect(await screen.findByText("'트랙' 값을 입력하세요.")).toBeInTheDocument();
    expect(calls).toHaveLength(0);
    await user.type(screen.getByLabelText("트랙"), "AI");
    expect(screen.getByLabelText("담당")).toHaveAttribute("placeholder", "비우면 기본값 운영팀");
    await user.clear(screen.getByLabelText("팀 끝 번호"));
    await user.type(screen.getByLabelText("팀 끝 번호"), "2");
    expect(screen.getByText("2개 만들어요. {팀 번호}는 1 ~ 2로 채워요.")).toBeInTheDocument();
    // 이 값으로 만들어지는 이름 (F141)
    expect(screen.getByRole("list", { name: "팀 값으로 만들어지는 이름" })).toHaveTextContent("역할12기 1팀, 12기 2팀");
    await user.type(screen.getByLabelText("스터디 1번째 값"), "알고리즘");
    await user.click(screen.getByRole("button", { name: "값 추가" }));
    await user.type(screen.getByLabelText("스터디 2번째 값"), "CS");
    const study = screen.getByRole("list", { name: "스터디 값으로 만들어지는 이름" });
    expect(
      within(study)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual(["카테고리알고리즘 스터디, CS 스터디", "채널알고리즘-AI, CS-AI"]);
    expect(screen.getByRole("button", { name: "사용자 변수 설명" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "시스템 변수 설명" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "반복 생성 변수 팀 설명" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "다음 · 미리보기" }));

    // 미리보기: 요약, 충돌 안내, 처음엔 '그대로'를 숨긴다
    const summary = await screen.findByLabelText("항목 요약");
    expect(within(summary).getByText("생성").nextSibling).toHaveTextContent("2");
    expect(screen.getByText("충돌 1개 · 건너뜀 0개는 적용하지 않아요.")).toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: "변경 12기 운영진" })).toHaveTextContent("바뀔 설정: 색, 권한");
    expect(screen.getByRole("listitem", { name: "생성 공지 › 공지사항" })).toBeInTheDocument();
    expect(screen.queryByRole("listitem", { name: "그대로 12기 수강생" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("switch", { name: "그대로인 항목도 보기" }));
    expect(screen.getByRole("listitem", { name: "그대로 12기 수강생" })).toBeInTheDocument();
    expect(calls[0]?.body).toEqual({
      template_id: T_COURSE,
      variables: { 트랙: "AI", 담당: "운영팀" },
      repeats: {
        team: { start: 1, end: 2 },
        study: { values: ["알고리즘", "CS"] },
      },
    });

    await user.click(screen.getByRole("button", { name: "적용" }));
    const dialog = await screen.findByRole("dialog", { name: "템플릿을 적용할까요?" });
    expect(dialog).toHaveTextContent("생성 2개 · 변경 1개");
    await user.click(within(dialog).getByRole("button", { name: "적용" }));
    await waitFor(() => expect(calls.map((c) => c.method)).toEqual(["PLAN", "APPLY"]));
    expect(calls[1]?.body).toEqual(calls[0]?.body);

    // 적용 상세: 진행 막대와 항목별 결과
    expect(await screen.findByText("적용하고 있어요")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "적용 진행" })).toHaveAttribute("aria-valuenow", "50");
    expect(screen.getByRole("listitem", { name: "생성 공지 › 공지사항" })).toHaveTextContent("권한이 없습니다.");
  });

  it("입력을 바꾸면 미리보기를 다시 받는다", async () => {
    const calls = mockApi();
    const user = userEvent.setup();
    await renderRoute(TAB);
    await user.click(await screen.findByRole("button", { name: "템플릿 적용" }));
    await user.click(await screen.findByRole("radio", { name: /최소 구성/ }));
    await user.click(screen.getByRole("button", { name: "다음 · 값 입력" }));
    expect(await screen.findByText("이 템플릿은 입력할 값이 없어요.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "다음 · 미리보기" }));
    expect(await screen.findByLabelText("항목 요약")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "이전" }));
    await user.click(await screen.findByRole("button", { name: "이전" }));
    await user.click(await screen.findByRole("radio", { name: /백엔드 기수 서버/ }));
    await user.click(screen.getByRole("button", { name: "다음 · 값 입력" }));
    await user.type(await screen.findByLabelText("트랙"), "AI");
    await user.type(screen.getByLabelText("스터디 1번째 값"), "알고리즘");
    await user.click(screen.getByRole("button", { name: "다음 · 미리보기" }));
    await screen.findByLabelText("항목 요약");
    expect(calls.map((c) => c.body.template_id)).toEqual([T_PLAIN, T_COURSE]);
  });

  it("서버가 입력을 거부하면 사유를 항목별로 보여 준다", async () => {
    mockApi({
      planError: {
        status: 422,
        code: "invalid_template_input",
        message: "적용 입력값이 올바르지 않습니다: 역할 이름이 겹칩니다 / 채널 이름이 깁니다",
      },
    });
    const user = userEvent.setup();
    await renderRoute(TAB);
    await user.click(await screen.findByRole("button", { name: "템플릿 적용" }));
    await user.click(await screen.findByRole("radio", { name: /최소 구성/ }));
    await user.click(screen.getByRole("button", { name: "다음 · 값 입력" }));
    await user.click(await screen.findByRole("button", { name: "다음 · 미리보기" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("역할 이름이 겹칩니다");
    expect(alert).toHaveTextContent("채널 이름이 깁니다");
  });

  it("진행 중인 적용이 있으면 [템플릿 적용]이 꺼지고 [진행 보기]로 상세를 연다", async () => {
    mockApi({
      history: [application({ status: "IN_PROGRESS", progress: { done: 1, total: 4 }, finished_at: null })],
      applied: detail(),
    });
    const user = userEvent.setup();
    await renderRoute(TAB);
    expect(await screen.findByText("백엔드 기수 서버 템플릿을 적용하고 있어요 (1/4)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "템플릿 적용" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "진행 보기" }));
    expect(await screen.findByText("적용을 마쳤어요")).toBeInTheDocument();
    expect(screen.getByText("AI")).toBeInTheDocument();
    expect(screen.getByText("1 ~ 2")).toBeInTheDocument();
    expect(screen.getByText("반복 생성 변수 · 팀")).toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: "충돌 공지" })).toHaveTextContent("건너뜀");
    await user.click(screen.getByRole("button", { name: "템플릿 탭으로" }));
    expect(await screen.findByRole("button", { name: "템플릿 적용" })).toBeInTheDocument();
  });

  it("적용 이력은 20건씩, 목록 끝이 보이면 다음 묶음을 이어 붙인다 (FD-6c-2)", async () => {
    const observers: ((entries: { isIntersecting: boolean }[]) => void)[] = [];
    vi.stubGlobal(
      "IntersectionObserver",
      class {
        constructor(cb: (entries: { isIntersecting: boolean }[]) => void) {
          observers.push(cb);
        }
        observe() {}
        disconnect() {}
      },
    );
    const history = Array.from({ length: 25 }, (_, i) =>
      application({
        id: `0b9e8c2a-5555-4c3d-8e9f-${String(i).padStart(12, "0")}`,
        template_name: `템플릿 ${i + 1}`,
        status: i === 1 ? "FAILED" : "SUCCEEDED",
        failed: i === 1 ? 2 : 0,
      }),
    );
    mockApi({ history });
    await renderRoute(TAB);
    expect(await screen.findByText("적용 이력 25건")).toBeInTheDocument();
    const list = screen.getByRole("list", { name: "적용 이력" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(20);
    expect(within(list).getByRole("button", { name: "템플릿 2 적용 실패" })).toHaveTextContent("실패 2");
    observers.at(-1)?.([{ isIntersecting: true }]);
    await waitFor(() => expect(within(list).getAllByRole("listitem")).toHaveLength(25));
    expect(await screen.findByText("25건을 모두 봤어요")).toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});
