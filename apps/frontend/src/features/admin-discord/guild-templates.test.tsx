import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess, StaffCohort } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { Expansion } from "./guild-template-preview";
import {
  canManageGuildTemplate,
  type GuildTemplate,
  type GuildTemplateContent,
  type TemplateOverwrite,
} from "./guild-templates";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const BOOTCAMP = "0b9e8c2a-1111-4c3d-8e9f-000000000001";
const OTHER = "0b9e8c2a-1111-4c3d-8e9f-000000000002";
const COHORT = "0b9e8c2a-2222-4c3d-8e9f-000000000012";
const T_COMMON = "0b9e8c2a-3333-4c3d-8e9f-000000000001";
const T_COURSE = "0b9e8c2a-3333-4c3d-8e9f-000000000002";
const T_NEW = "0b9e8c2a-3333-4c3d-8e9f-000000000003";
const T_GROUP = "0b9e8c2a-3333-4c3d-8e9f-000000000004";

const COHORTS: StaffCohort[] = [
  {
    id: COHORT,
    bootcamp_id: BOOTCAMP,
    bootcamp_name: "백엔드",
    cohort_number: 12,
    start_date: "2026-11-01",
    end_date: "2027-04-30",
    status: "ONGOING",
  },
];

const CONTENT: GuildTemplateContent = {
  kind: "BASIC",
  variables: [{ name: "트랙", default: null }],
  roles: [
    {
      key: "staff",
      name: "{기수} 운영진",
      color: "#5865f2",
      hoist: true,
      mentionable: false,
      permissions: ["MANAGE_MESSAGES", "ADMINISTRATOR"],
    },
    { key: "student", name: "{기수} 수강생", color: null, hoist: false, mentionable: true, permissions: [] },
  ],
  everyone_permissions: null,
  channels: [
    { type: "TEXT", name: "공지", topic: "{기수} 공지", sync_permissions: false, overwrites: [], per_group: false },
  ],
  categories: [
    {
      key: "staff-cat",
      name: "운영진",
      overwrites: [
        { role: "@everyone", view_channel: "deny", send_messages: "inherit" },
        { role: "staff", view_channel: "allow", send_messages: "allow" },
      ],
      channels: [{ type: "TEXT", name: "운영-회의", sync_permissions: true, overwrites: [], per_group: false }],
      per_group: false,
    },
    {
      key: "team-cat",
      name: "팀 공간",
      overwrites: [{ role: "멘토", view_channel: "allow", send_messages: "inherit" }],
      channels: [{ type: "VOICE", name: "팀-음성", sync_permissions: false, overwrites: [], per_group: false }],
      per_group: false,
    },
  ],
};

function template(id: string, name: string, extra: Partial<GuildTemplate> = {}): GuildTemplate {
  return {
    id,
    bootcamp_id: null,
    bootcamp_name: null,
    name,
    description: null,
    kind: "BASIC",
    counts: { roles: 2, categories: 2, channels: 3, role_kinds: 0 },
    applied_cohort_count: 0,
    content: CONTENT,
    created_at: "2026-12-01T01:00:00Z",
    updated_at: "2026-12-02T01:00:00Z",
    ...extra,
  };
}

const GROUP_CONTENT: GuildTemplateContent = {
  kind: "PROJECT",
  variables: [],
  group: {
    role_name: "프로젝트_{팀명}",
    example_values: ["1팀", "2팀"],
    role: { color: "#57f287", hoist: false, mentionable: true, permissions: ["VIEW_CHANNEL"] },
    role_kinds: [
      {
        name: "리더",
        role_name: "프로젝트_{팀명}_리더",
        color: null,
        hoist: false,
        mentionable: false,
        permissions: [],
      },
    ],
  },
  // 그룹형에는 공통 역할·@everyone 권한이 없다 (G39)
  roles: [],
  everyone_permissions: null,
  channels: [],
  categories: [
    {
      key: "team",
      name: "{팀명} 공간",
      overwrites: [
        { role: "@everyone", view_channel: "deny", send_messages: "inherit" },
        { role: "@group", view_channel: "allow", send_messages: "inherit" },
      ],
      channels: [{ type: "TEXT", name: "잡담", sync_permissions: true, overwrites: [], per_group: false }],
      per_group: true,
    },
    {
      key: "notice",
      name: "안내",
      overwrites: [],
      channels: [{ type: "TEXT", name: "공지", sync_permissions: true, overwrites: [], per_group: false }],
      per_group: false,
    },
  ],
};
const GROUP_TEMPLATE = template(T_GROUP, "프로젝트 팀", {
  bootcamp_id: BOOTCAMP,
  bootcamp_name: "백엔드",
  kind: "PROJECT",
  counts: { roles: 0, categories: 2, channels: 2, role_kinds: 1 },
  content: GROUP_CONTENT,
});

const TEMPLATES = [
  template(T_COMMON, "기본 서버", { description: "모든 과정 공통" }),
  template(T_COURSE, "백엔드 서버", { bootcamp_id: BOOTCAMP, bootcamp_name: "백엔드", applied_cohort_count: 2 }),
];

type Scope = Partial<StaffAccess["permissions"][number]>;
function access(scope: Scope, codes: string[]): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [], ...scope })),
    cohorts: COHORTS,
  };
}

const READ = "discord.guild_template.read";
const MANAGE = "discord.guild_template.manage";

function mockApi({
  codes = [READ, MANAGE],
  scope = {} as Scope,
  empty = false,
  saveError = null as string | null,
  expandError = null as string | null,
  group = GROUP_CONTENT,
} = {}) {
  const calls: { method: string; id?: string; query?: string; body?: unknown }[] = [];
  const created: GuildTemplate[] = [];
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(access(scope, codes))),
    http.get(apiUrl("/api/v1/admin/discord/guild-templates"), ({ request }) => {
      const url = new URL(request.url);
      calls.push({ method: "LIST", query: url.searchParams.toString() });
      const items = empty ? [] : TEMPLATES;
      return HttpResponse.json({
        items,
        total: items.length,
        limit: 50,
        offset: 0,
        counts: { ALL: items.length, BOOTCAMP: empty ? 0 : 1, COMMON: empty ? 0 : 1 },
      });
    }),
    http.get(apiUrl("/api/v1/admin/discord/guild-templates/{template_id}"), ({ params }) => {
      const t = [...TEMPLATES, { ...GROUP_TEMPLATE, content: group }, ...created].find(
        (x) => x.id === params.template_id,
      );
      return t
        ? HttpResponse.json(t)
        : HttpResponse.json({ error: { code: "guild_template_not_found", message: "없음" } }, { status: 404 });
    }),
    http.post(apiUrl("/api/v1/admin/discord/guild-templates"), async ({ request }) => {
      // 테스트 경계: 요청 본문은 화면이 만든 추가 요청이다
      const body = (await request.json()) as Record<string, unknown>;
      calls.push({ method: "POST", body });
      const t = template(T_NEW, String(body.name), { bootcamp_id: (body.bootcamp_id as string) ?? null });
      created.push(t);
      return HttpResponse.json(t, { status: 201 });
    }),
    http.put(apiUrl("/api/v1/admin/discord/guild-templates/{template_id}"), async ({ params, request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      calls.push({ method: "PUT", id: String(params.template_id), body });
      if (saveError)
        return HttpResponse.json(
          { error: { code: "invalid_guild_template", message: `템플릿 구성이 올바르지 않습니다: ${saveError}` } },
          { status: 422 },
        );
      return HttpResponse.json({ ...TEMPLATES[1], name: String(body.name) });
    }),
    http.post(apiUrl("/api/v1/admin/discord/guild-template-expansions"), async ({ request }) => {
      // 테스트 경계: 요청 본문은 화면이 만든 펼쳐 보기 요청이다
      const body = (await request.json()) as ExpansionBody;
      calls.push({ method: "EXPAND", body });
      if (expandError)
        return HttpResponse.json(
          { error: { code: "invalid_template_input", message: `펼친 결과가 올바르지 않습니다: ${expandError}` } },
          { status: 422 },
        );
      return HttpResponse.json(fakeExpansion(body));
    }),
    http.delete(apiUrl("/api/v1/admin/discord/guild-templates/{template_id}"), ({ params }) => {
      calls.push({ method: "DELETE", id: String(params.template_id) });
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return calls;
}

const PATH = "/admin/discord/guild-templates";

type ExpansionBody = {
  content: GuildTemplateContent;
  cohort_id: string | null;
  variables: Record<string, string>;
  groups?: string[] | null;
};

/** 테스트용 펼치기: 값을 채우고 숫자 범위는 첫 번호만 (실제 펼치기는 백엔드 테스트가 본다) */
function fakeExpansion(body: ExpansionBody): Expansion {
  const cohort = COHORTS.find((c) => c.id === body.cohort_id);
  const values: Record<string, string> = {
    "과정 코드": cohort ? "BE" : "OZ",
    과정명: cohort?.bootcamp_name ?? "오즈 과정",
    기수: cohort ? `${cohort.cohort_number}기` : "1기",
    ...body.variables,
  };
  const fill = (text: string) => text.replace(/\{([^{}]+)\}/g, (whole, name: string) => values[name] ?? whole);
  const overwrites = (rows: TemplateOverwrite[] | undefined) =>
    (rows ?? []).map((o) => ({
      kind: o.role === "@everyone" ? ("EVERYONE" as const) : ("TEMPLATE" as const),
      ref: o.role === "@everyone" ? "@everyone" : `role:${o.role}`,
      view_channel: o.view_channel ?? "inherit",
      send_messages: o.send_messages ?? "inherit",
    }));
  const c = body.content;
  return {
    system: { "과정 코드": values["과정 코드"]!, 과정명: values.과정명!, 기수: values.기수! },
    roles: (c.roles ?? []).map((r) => ({
      id: `role:${r.key}`,
      name: fill(r.name),
      color: r.color ?? null,
      hoist: r.hoist,
      mentionable: r.mentionable,
      permissions: r.permissions ?? [],
      repeat_label: null,
    })),
    everyone_permissions: c.everyone_permissions ?? null,
    categories: (c.categories ?? []).map((k) => ({
      id: `category:${k.key}`,
      name: fill(k.name),
      overwrites: overwrites(k.overwrites),
      repeat_label: null,
    })),
    channels: [
      ...(c.channels ?? []).map((ch, i) => ({ ch, id: `channel:-:${i}`, category: null })),
      ...(c.categories ?? []).flatMap((k) =>
        (k.channels ?? []).map((ch, i) => ({ ch, id: `channel:${k.key}:${i}`, category: `category:${k.key}` })),
      ),
    ].map(({ ch, id, category }) => ({
      id,
      category_id: category,
      type: ch.type,
      name: fill(ch.name),
      topic: ch.topic ? fill(ch.topic) : null,
      sync_permissions: !!category && ch.sync_permissions,
      overwrites: overwrites(ch.overwrites),
      repeat_label: null,
    })),
  };
}

describe("서버 템플릿 도우미", () => {
  it("공통 템플릿은 데이터 범위 전체만, 과정 템플릿은 그 과정 범위면 고칠 수 있다", () => {
    const scoped = access({ is_global: false, bootcamp_ids: [BOOTCAMP] }, [MANAGE]);
    expect(canManageGuildTemplate(scoped, BOOTCAMP)).toBe(true);
    expect(canManageGuildTemplate(scoped, OTHER)).toBe(false);
    expect(canManageGuildTemplate(scoped, null)).toBe(false);
    expect(canManageGuildTemplate(access({}, [MANAGE]), null)).toBe(true);
  });
});

describe("디스코드 › 서버 템플릿 (FD-6a)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  it("범위 탭 건수와 표: 범위·과정·구성·적용 기수", async () => {
    mockApi();
    await renderRoute(PATH);
    const table = await screen.findByRole("table", { name: "서버 템플릿" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((r) => r.getAttribute("aria-label"))).toEqual(["기본 서버", "백엔드 서버"]);
    expect(rows[0]).toHaveTextContent("기본 서버모든 과정 공통공통모든 과정역할 2 · 카테고리 2 · 채널 3—26.12.02");
    expect(rows[1]).toHaveTextContent("백엔드 서버과정백엔드역할 2 · 카테고리 2 · 채널 32개26.12.02");
    const tabs = screen.getByRole("navigation", { name: "범위" });
    expect(within(tabs).getByRole("link", { name: "전체 2" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: "공통 1" })).toBeInTheDocument();
  });

  it("주소의 범위·과정·검색으로 목록을 요청한다", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?scope=BOOTCAMP&bootcamp=${BOOTCAMP}&q=백엔드`);
    await screen.findByRole("table", { name: "서버 템플릿" });
    expect(Object.fromEntries(new URLSearchParams(calls.find((c) => c.method === "LIST")!.query))).toEqual({
      limit: "50",
      offset: "0",
      common: "false",
      bootcamp_id: BOOTCAMP,
      q: "백엔드",
    });
  });

  it("템플릿이 없으면 빈 안내", async () => {
    mockApi({ empty: true });
    await renderRoute(PATH);
    expect(await screen.findByText("서버 템플릿이 없어요")).toBeInTheDocument();
  });

  it("정보 탭: 기본 정보·사용자 변수·@everyone", async () => {
    mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}`);
    const sheet = await screen.findByRole("dialog", { name: "백엔드 서버" });
    expect(within(sheet).getByText("서버 템플릿 · 백엔드")).toBeInTheDocument();
    expect(within(sheet).getByRole("listitem", { name: "트랙" })).toHaveTextContent(
      "{트랙}기본값 없음 (적용할 때 꼭 입력)",
    );
    expect(within(sheet).getByRole("button", { name: "사용자 변수 설명" })).toBeInTheDocument();
    expect(within(sheet).getByText("서버의 @everyone 권한을 건드리지 않아요.")).toBeInTheDocument();
  });

  it("역할 탭: 고른 역할의 권한(위험 권한 포함)", async () => {
    mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}&tab=roles`);
    const sheet = await screen.findByRole("dialog", { name: "백엔드 서버" });
    const list = within(sheet).getByRole("navigation", { name: "역할 목록" });
    expect(
      within(list)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["기수 운영진", "기수 수강생"]);
    expect(within(sheet).getByText("관리자")).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(within(list).getByRole("button", { name: /수강생/ }));
    expect(within(sheet).getByText("켠 권한이 없어요.")).toBeInTheDocument();
  });

  it("그룹형 정보·역할 탭: 유형·그룹 정보·만들어질 역할, 그룹 역할 목록만 (F150·G39)", async () => {
    mockApi();
    await renderRoute(`${PATH}?template=${T_GROUP}`);
    const sheet = await screen.findByRole("dialog", { name: "프로젝트 팀" });
    expect(sheet).toHaveTextContent("유형프로젝트");
    expect(within(sheet).getByText("그룹 정보")).toBeInTheDocument();
    expect(within(sheet).queryByText("@everyone 권한")).not.toBeInTheDocument();
    expect(
      within(within(sheet).getByRole("list", { name: "만들어질 역할" }))
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual(["프로젝트_1팀, 프로젝트_1팀_리더", "프로젝트_2팀, 프로젝트_2팀_리더"]);

    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("link", { name: /^역할/ }));
    const nav = within(sheet).getByRole("navigation", { name: "역할 목록" });
    expect(nav).toHaveTextContent(/^그룹 역할 · 팀명마다 · 예시 2개/);
    expect(nav).not.toHaveTextContent("공통 역할");
    const groups = within(nav).getByRole("list", { name: "새 그룹 기본값 목록" });
    expect(
      within(groups)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["프로젝트_팀명", "프로젝트_팀명_리더"]);
    await user.click(within(groups).getByRole("button", { name: "프로젝트_팀명_리더" }));
    expect(sheet).toHaveTextContent("역할 구분");
    expect(sheet).toHaveTextContent("예시 이름프로젝트_1팀_리더, 프로젝트_2팀_리더");
    // 만들어질 그룹 역할 (F152): 예시 그룹마다 펼친 역할, 고르면 그룹·설정
    const expanded = within(nav).getByRole("list", { name: "만들어질 그룹 역할 목록" });
    expect(
      within(expanded)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["프로젝트_1팀", "프로젝트_1팀_리더", "프로젝트_2팀", "프로젝트_2팀_리더"]);
    await user.click(within(expanded).getByRole("button", { name: "프로젝트_2팀" }));
    expect(sheet).toHaveTextContent("팀명2팀");
    expect(sheet).toHaveTextContent("설정기본값 따름");
  });

  it("조회 패널 역할 탭: 따로 둔 그룹 역할은 '따로'와 그 설정을 보여 준다 (F152)", async () => {
    const own = { color: "#ff0000", hoist: true, mentionable: false, permissions: [] };
    mockApi({
      group: {
        ...GROUP_CONTENT,
        group: { ...GROUP_CONTENT.group!, overrides: [{ value: "2팀", role: own, role_kinds: [] }] },
      },
    });
    await renderRoute(`${PATH}?template=${T_GROUP}&tab=roles`);
    const sheet = await screen.findByRole("dialog", { name: "프로젝트 팀" });
    const expanded = within(sheet).getByRole("list", { name: "만들어질 그룹 역할 목록" });
    const row = within(expanded).getByRole("button", { name: /^프로젝트_2팀따로$/ });
    const user = userEvent.setup();
    await user.click(row);
    expect(sheet).toHaveTextContent("설정따로 설정");
    expect(sheet).toHaveTextContent("#ff0000");
    expect(sheet).toHaveTextContent("따로 표시예");
  });

  it("채널 탭: 비공개 카테고리의 역할별 권한, 동기화 채널, 서버 역할", async () => {
    mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}&tab=channels`);
    const sheet = await screen.findByRole("dialog", { name: "백엔드 서버" });
    const user = userEvent.setup();
    const tree = within(sheet).getByRole("navigation", { name: "채널 목록" });
    await user.click(within(tree).getByRole("button", { name: "운영진비공개" }));
    const table = within(sheet).getByRole("table", { name: "역할별 권한" });
    expect(
      within(table)
        .getAllByRole("row")
        .slice(1)
        .map((r) => r.textContent),
    ).toEqual(["@everyone거부상속", "기수 운영진허용허용"]);
    await user.click(within(tree).getByRole("button", { name: "운영-회의비공개" }));
    expect(within(sheet).getByText("카테고리 권한을 그대로 따라요.")).toBeInTheDocument();
    await user.click(within(tree).getByRole("button", { name: "팀-음성" }));
    expect(within(sheet).getByText("하나만")).toBeInTheDocument();
    await user.click(within(tree).getByRole("button", { name: "팀 공간" }));
    expect(within(sheet).getByRole("table", { name: "역할별 권한" })).toHaveTextContent("멘토서버 역할허용상속");
  });

  it("삭제: 확인 후 DELETE, 패널을 닫는다", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=${T_COMMON}`);
    const sheet = await screen.findByRole("dialog", { name: "기본 서버" });
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("button", { name: "더보기" }));
    await user.click(await screen.findByRole("menuitem", { name: "삭제" }));
    const dialog = await screen.findByRole("dialog", { name: "템플릿을 삭제할까요?" });
    await user.click(within(dialog).getByRole("button", { name: "삭제" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.method === "DELETE")).toEqual([{ method: "DELETE", id: T_COMMON }]),
    );
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "기본 서버" })).not.toBeInTheDocument());
  });

  it("과정 범위 관리자는 공통 템플릿을 고치거나 지울 수 없고 복제만 한다", async () => {
    mockApi({ scope: { is_global: false, bootcamp_ids: [BOOTCAMP] } });
    await renderRoute(`${PATH}?template=${T_COMMON}`);
    const sheet = await screen.findByRole("dialog", { name: "기본 서버" });
    // 패널이 열려 있어 표는 가려진다(hidden): 표까지 그려졌으면 권한 조회도 끝났다
    await screen.findByRole("table", { name: "서버 템플릿", hidden: true });
    expect(within(sheet).queryByRole("button", { name: "수정" })).not.toBeInTheDocument();
    await userEvent.setup().click(within(sheet).getByRole("button", { name: "더보기" }));
    expect(await screen.findByRole("menuitem", { name: "복제" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "삭제" })).not.toBeInTheDocument();
  });

  it("조회 권한만 있으면 [템플릿 추가]·[수정]·더보기가 없다", async () => {
    mockApi({ codes: [READ] });
    await renderRoute(`${PATH}?template=${T_COMMON}`);
    const sheet = await screen.findByRole("dialog", { name: "기본 서버" });
    await screen.findByRole("table", { name: "서버 템플릿", hidden: true });
    expect(within(sheet).queryByRole("button", { name: "수정" })).not.toBeInTheDocument();
    expect(within(sheet).queryByRole("button", { name: "더보기" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "템플릿 추가", hidden: true })).not.toBeInTheDocument();
  });

  it("없는 템플릿은 찾을 수 없다는 안내", async () => {
    mockApi();
    await renderRoute(`${PATH}?template=0b9e8c2a-3333-4c3d-8e9f-000000000099`);
    expect(await screen.findByText("템플릿을 찾을 수 없어요")).toBeInTheDocument();
  });
});

const STEP_BAR = (form: HTMLElement) => within(form.parentElement!).getByRole("list", { name: "단계" });

/** 수정 위저드: 단계 표시의 미리보기로 가서 [저장] */
async function saveFromPreview(user: ReturnType<typeof userEvent.setup>, form: HTMLElement) {
  await user.click(within(STEP_BAR(form)).getByRole("button", { name: "미리보기 단계로" }));
  await clickWhenReady(user, form, "저장");
}

/** 미리보기 단계의 [생성]·[저장]: 예시 값으로 펼친 뒤에 눌린다 (F140) */
async function clickWhenReady(user: ReturnType<typeof userEvent.setup>, form: HTMLElement, name: string) {
  const button = await within(form).findByRole("button", { name });
  await waitFor(() => expect(button).toBeEnabled());
  await user.click(button);
}

/** [+ 값 넣기] 창에서 값 하나를 넣는다 */
async function insertValue(user: ReturnType<typeof userEvent.setup>, button: HTMLElement, name: string) {
  await user.click(button);
  const picker = await screen.findByRole("dialog", { name: "값 넣기" });
  await user.click(within(picker).getByRole("button", { name }));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "값 넣기" })).not.toBeInTheDocument());
}

describe("서버 템플릿 등록·수정 위저드 (FD-6d-1)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  it("[템플릿 추가]: 기본 정보 → 역할(값 넣기·물어볼 값 만들기·@everyone) → 미리보기에서 생성", async () => {
    const calls = mockApi();
    await renderRoute(PATH);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("link", { name: "템플릿 추가" }));
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    // 추가는 단계 표시를 눌러 건너뛸 수 없다
    expect(within(STEP_BAR(form)).queryByRole("button")).not.toBeInTheDocument();
    await user.type(within(form).getByLabelText("이름"), "새 서버");
    await user.click(within(form).getByRole("combobox", { name: "과정" }));
    await user.click(await screen.findByRole("option", { name: "백엔드" }));
    await user.click(within(form).getByRole("button", { name: "다음 · 역할" }));

    await user.click(within(form).getByRole("button", { name: "역할 추가" }));
    const editor = within(form).getByRole("region", { name: "역할 편집" });
    await insertValue(user, within(editor).getByRole("button", { name: "역할 이름에 값 넣기" }), "{기수} 넣기");
    await user.type(within(editor).getByLabelText("이름"), " 멘토 ");
    await user.click(within(editor).getByRole("button", { name: "역할 이름에 값 넣기" }));
    const picker = await screen.findByRole("dialog", { name: "값 넣기" });
    await user.click(within(picker).getByRole("button", { name: "새로 만들기" }));
    await user.type(within(picker).getByLabelText("이름"), "트랙");
    await user.type(within(picker).getByLabelText("기본값"), "웹");
    await user.click(within(picker).getByRole("button", { name: "만들고 넣기" }));
    expect(within(editor).getByLabelText("이름")).toHaveValue("{기수} 멘토 {트랙}");
    // 예시는 고른 과정의 최근 기수와 기본값으로
    expect(within(editor).getByLabelText("역할 이름 예시")).toHaveTextContent("예: 12기 멘토 웹");

    await user.click(within(form).getByRole("button", { name: /^@everyone/ }));
    await user.click(within(form).getByRole("radio", { name: "템플릿대로 맞추기" }));
    await user.click(within(form).getByRole("button", { name: /^일반/ }));
    await user.click(within(form).getByRole("checkbox", { name: "채널 보기" }));
    await user.click(within(form).getByRole("button", { name: "다음 · 카테고리·채널" }));
    await user.click(within(form).getByRole("button", { name: "다음 · 미리보기" }));
    const roles = await within(form).findByRole("complementary", { name: "미리보기 역할" });
    expect(roles).toHaveTextContent("12기 멘토 웹");
    await clickWhenReady(user, form, "생성");
    await waitFor(() =>
      expect(calls.filter((c) => c.method === "POST")).toEqual([
        {
          method: "POST",
          body: {
            name: "새 서버",
            description: null,
            bootcamp_id: BOOTCAMP,
            content: {
              kind: "BASIC",
              variables: [{ name: "트랙", default: "웹" }],
              group: null,
              roles: [
                {
                  key: "role_1",
                  name: "{기수} 멘토 {트랙}",
                  color: null,
                  hoist: false,
                  mentionable: false,
                  permissions: ["VIEW_CHANNEL", "SEND_MESSAGES"],
                },
              ],
              everyone_permissions: ["VIEW_CHANNEL"],
              categories: [],
              channels: [],
            },
          },
        },
      ]),
    );
    expect(await screen.findByRole("dialog", { name: "새 서버" })).toBeInTheDocument();
  });

  it("[템플릿 추가] 그룹형: 유형 카드 → 그룹 정보(숫자로 채우기·역할 구분·만들어질 역할) → 생성 (F144)", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=new&step=info`);
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    const user = userEvent.setup();
    const kinds = within(form).getByRole("radiogroup", { name: "템플릿 유형" });
    expect(within(kinds).getByRole("radio", { name: /과정별 기본 템플릿/ })).toHaveAttribute("aria-checked", "true");
    expect(within(kinds).getByRole("radio", { name: /과정별 기본 템플릿/ })).toHaveTextContent(
      "과정-기수 운영과 베이스캠프 운영에 필요한 역할, 카테고리 및 채널이 포함된 템플릿이에요.",
    );
    expect(within(STEP_BAR(form)).queryByText("그룹 정보")).not.toBeInTheDocument();
    await user.type(within(form).getByLabelText("이름"), "프로젝트 팀");
    await user.click(within(form).getByRole("combobox", { name: "과정" }));
    await user.click(await screen.findByRole("option", { name: "백엔드" }));
    await user.click(within(kinds).getByRole("radio", { name: /프로젝트/ }));
    expect(within(kinds).getByRole("radio", { name: /프로젝트/ })).toHaveTextContent(
      "팀 프로젝트 운영을 위한 템플릿이에요.",
    );
    expect(within(STEP_BAR(form)).getByText("그룹 정보")).toBeInTheDocument();
    await user.click(within(form).getByRole("button", { name: "다음 · 그룹 정보" }));

    // 빈 예시 값은 다음 단계로 가지 않는다
    await user.click(await within(form).findByRole("button", { name: "다음 · 역할" }));
    expect(within(form).getByRole("list", { name: "구성 오류" })).toHaveTextContent(
      "그룹 정보: 예시 팀명 1번째 값을 입력하세요.",
    );
    await user.click(within(form).getByRole("button", { name: "숫자로 채우기" }));
    const fill = await screen.findByRole("dialog", { name: "숫자로 채우기" });
    await user.clear(within(fill).getByLabelText("끝 번호"));
    await user.type(within(fill).getByLabelText("끝 번호"), "4");
    expect(within(fill).getByLabelText("채울 값")).toHaveTextContent("1팀, 2팀, 3팀 … · 총 4개");
    await user.click(within(fill).getByRole("button", { name: "채우기" }));
    expect(within(form).getByLabelText("예시 팀명 4번째 값")).toHaveValue("4팀");
    await user.click(within(form).getByRole("button", { name: "4번째 값 빼기" }));
    await user.click(within(form).getByRole("button", { name: "역할 구분 추가" }));
    await user.type(within(form).getByLabelText("역할 구분 1번째"), "리더");
    expect(
      within(within(form).getByRole("list", { name: "만들어질 역할" }))
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual([
      "프로젝트_1팀, 프로젝트_1팀_리더",
      "프로젝트_2팀, 프로젝트_2팀_리더",
      "프로젝트_3팀, 프로젝트_3팀_리더",
    ]);
    expect(
      within(form).getByText("예시 값으로 총 6개. 실제로는 적용할 때 넣은 목록으로 만들어요."),
    ).toBeInTheDocument();

    await user.click(within(form).getByRole("button", { name: "다음 · 역할" }));
    await user.click(await within(form).findByRole("button", { name: "다음 · 카테고리·채널" }));
    await user.click(within(form).getByRole("button", { name: "다음 · 미리보기" }));
    await clickWhenReady(user, form, "생성");
    await waitFor(() => expect(calls.filter((c) => c.method === "POST")).toHaveLength(1));
    const body = calls.find((c) => c.method === "POST")!.body as { content: GuildTemplateContent };
    expect(body.content.kind).toBe("PROJECT");
    expect(body.content.group).toEqual({
      role_name: "프로젝트_{팀명}",
      example_values: ["1팀", "2팀", "3팀"],
      role: { color: null, hoist: false, mentionable: false, permissions: [] },
      role_kinds: [
        {
          name: "리더",
          role_name: "프로젝트_{팀명}_리더",
          color: null,
          hoist: false,
          mentionable: false,
          permissions: [],
        },
      ],
      overrides: [],
    });
  });

  it("유형을 기본으로 되돌리면 그룹 정보 단계가 빠진다", async () => {
    mockApi();
    await renderRoute(`${PATH}?template=new&step=info`);
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    const user = userEvent.setup();
    const kinds = within(form).getByRole("radiogroup", { name: "템플릿 유형" });
    await user.click(within(kinds).getByRole("radio", { name: /수준별 학습/ }));
    expect(within(STEP_BAR(form)).getByText("그룹 정보")).toBeInTheDocument();
    await user.click(within(kinds).getByRole("radio", { name: /과정별 기본 템플릿/ }));
    expect(within(STEP_BAR(form)).queryByText("그룹 정보")).not.toBeInTheDocument();
  });

  it("수정에서는 유형을 바꿀 수 없다", async () => {
    mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}&step=info`);
    const form = await screen.findByRole("form", { name: "템플릿 수정" });
    expect(within(form).queryByRole("radiogroup", { name: "템플릿 유형" })).not.toBeInTheDocument();
    expect(within(form).getByText("과정별 기본 템플릿")).toBeInTheDocument();
  });

  it("추가: 이름·과정을 넣지 않으면 다음 단계로 가지 않고, 주소로 건너뛰어도 기본 정보부터", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=new&step=preview`);
    const user = userEvent.setup();
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    expect(within(STEP_BAR(form)).getByText("기본 정보").closest("li")).toHaveAttribute("aria-current", "step");
    await user.click(within(form).getByRole("button", { name: "다음 · 역할" }));
    const errors = within(form).getByRole("list", { name: "구성 오류" });
    expect(errors).toHaveTextContent("템플릿 이름을 입력하세요.");
    expect(errors).toHaveTextContent("범위(과정 또는 공통)를 고르세요.");
    expect(within(form).getByLabelText("이름")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("과정 범위 관리자는 과정에 공통이 없다", async () => {
    mockApi({ scope: { is_global: false, bootcamp_ids: [BOOTCAMP] } });
    await renderRoute(`${PATH}?template=new&step=info`);
    const user = userEvent.setup();
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    await user.click(within(form).getByRole("combobox", { name: "과정" }));
    expect((await screen.findAllByRole("option")).map((o) => o.textContent)).toEqual(["백엔드"]);
  });

  it("복제: 같은 구성 · 이름 '… 사본', 쓰지 않는 물어볼 값은 생성할 때 뺀다", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}`);
    const sheet = await screen.findByRole("dialog", { name: "백엔드 서버" });
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("button", { name: "더보기" }));
    await user.click(await screen.findByRole("menuitem", { name: "복제" }));
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    expect(within(form).getByLabelText("이름")).toHaveValue("백엔드 서버 사본");
    expect(within(form).getByRole("combobox", { name: "과정" })).toHaveTextContent("백엔드");
    await user.click(within(form).getByRole("button", { name: "다음 · 역할" }));
    await user.click(within(form).getByRole("button", { name: "다음 · 카테고리·채널" }));
    await user.click(within(form).getByRole("button", { name: "다음 · 미리보기" }));
    await clickWhenReady(user, form, "생성");
    await waitFor(() => expect(calls.filter((c) => c.method === "POST")).toHaveLength(1));
    const body = calls.find((c) => c.method === "POST")!.body as { content: GuildTemplateContent };
    expect(body.content.roles?.map((r) => r.key)).toEqual(["staff", "student"]);
    expect(body.content.categories?.map((c) => c.key)).toEqual(["staff-cat", "team-cat"]);
    expect(body.content.variables).toEqual([]);
  });

  it("수정: 단계 표시로 바로 가고, 저장은 미리보기에서 — 서버의 구성 오류를 목록으로 보여 준다", async () => {
    const calls = mockApi({ saveError: "역할 1번째: 이름 오류 / 카테고리 2번째: 반복 변수 없음" });
    await renderRoute(`${PATH}?template=${T_COURSE}`);
    const sheet = await screen.findByRole("dialog", { name: "백엔드 서버" });
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("button", { name: "수정" }));
    const form = await screen.findByRole("form", { name: "템플릿 수정" });
    expect(within(form).queryByRole("button", { name: "저장" })).not.toBeInTheDocument();
    await user.click(within(STEP_BAR(form)).getByRole("button", { name: "미리보기 단계로" }));
    expect(await within(form).findByRole("button", { name: "저장" })).toBeDisabled();
    await user.click(within(STEP_BAR(form)).getByRole("button", { name: "기본 정보 단계로" }));
    const name = await within(form).findByLabelText("이름");
    await user.clear(name);
    await user.type(name, "백엔드 서버 v2");
    await saveFromPreview(user, form);
    const errors = await within(form).findByRole("list", { name: "구성 오류" });
    expect(
      within(errors)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual(["역할 1번째: 이름 오류", "카테고리 2번째: 반복 변수 없음"]);
    expect(calls.find((c) => c.method === "PUT")?.id).toBe(T_COURSE);
  });

  it("수정: 바꾼 뒤 [취소]하면 버릴지 묻고, 버리면 조회로 돌아간다", async () => {
    mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}&step=info`);
    const user = userEvent.setup();
    const form = await screen.findByRole("form", { name: "템플릿 수정" });
    await user.type(within(form).getByLabelText("설명"), "메모");
    await user.click(within(form).getByRole("button", { name: "취소" }));
    const dialog = await screen.findByRole("dialog", { name: "저장하지 않은 변경이 있어요" });
    await user.click(within(dialog).getByRole("button", { name: "버리고 닫기" }));
    expect(await screen.findByRole("dialog", { name: "백엔드 서버" })).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "템플릿 수정" })).not.toBeInTheDocument();
  });
});

describe("서버 템플릿 위저드 역할 단계 (FD-6d-1)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  async function openRoles() {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}&step=roles`);
    const form = await screen.findByRole("form", { name: "템플릿 수정" });
    return { calls, user: userEvent.setup(), form };
  }
  const putBody = async (calls: { method: string; body?: unknown }[]) => {
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT");
    if (!put) throw new Error("PUT 요청이 없어요");
    // 테스트 경계: 요청 본문은 화면이 만든 수정 요청이다
    return (put.body as { content: GuildTemplateContent }).content;
  };

  it("역할 추가: 값 넣기로 이름을 넣고 권한을 바꿔 저장하면 맨 아래에 새 역할", async () => {
    const { calls, user, form } = await openRoles();
    await user.click(within(form).getByRole("button", { name: "역할 추가" }));
    const editor = within(form).getByRole("region", { name: "역할 편집" });
    expect(within(editor).getByRole("heading", { name: "새 역할" })).toBeInTheDocument();
    await insertValue(user, within(editor).getByRole("button", { name: "역할 이름에 값 넣기" }), "{기수} 넣기");
    await user.type(within(editor).getByLabelText("이름"), " 멘토");
    await user.click(within(editor).getByRole("button", { name: /^텍스트/ }));
    await user.click(within(editor).getByRole("checkbox", { name: "메시지 보내기" }));
    await saveFromPreview(user, form);
    expect((await putBody(calls)).roles?.at(-1)).toEqual({
      key: "role_1",
      name: "{기수} 멘토",
      color: null,
      hoist: false,
      mentionable: false,
      permissions: ["VIEW_CHANNEL"],
    });
  });

  it("쓸 수 없는 변수가 있으면 알린다 (기본 템플릿의 {팀 번호})", async () => {
    const { user, form } = await openRoles();
    await user.type(within(form).getByLabelText("이름"), " {{팀 번호}");
    await user.click(within(form).getByRole("button", { name: "다음 · 카테고리·채널" }));
    expect(within(form).getByRole("list", { name: "구성 오류" })).toHaveTextContent(
      "쓸 수 없는 변수가 있어요: {팀 번호}",
    );
  });

  it("물어볼 값의 이름을 고치면 쓰는 이름도 함께 바뀐다", async () => {
    const { calls, user, form } = await openRoles();
    const editor = within(form).getByRole("region", { name: "역할 편집" });
    await insertValue(user, within(editor).getByRole("button", { name: "역할 이름에 값 넣기" }), "{트랙} 넣기");
    expect(within(editor).getByLabelText("이름")).toHaveValue("{기수} 운영진{트랙}");
    await user.click(within(editor).getByRole("button", { name: "역할 이름에 값 넣기" }));
    const picker = await screen.findByRole("dialog", { name: "값 넣기" });
    await user.click(within(picker).getByRole("button", { name: "트랙 고치기" }));
    const nameInput = within(picker).getByLabelText("이름");
    await user.clear(nameInput);
    await user.type(nameInput, "분야");
    await user.click(within(picker).getByRole("button", { name: "저장" }));
    expect(within(picker).getByRole("button", { name: "{분야} 넣기" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(within(editor).getByLabelText("이름")).toHaveValue("{기수} 운영진{분야}");
    await saveFromPreview(user, form);
    const content = await putBody(calls);
    expect(content.variables).toEqual([{ name: "분야", default: null }]);
    expect(content.roles?.[0]?.name).toBe("{기수} 운영진{분야}");
  });

  it("손잡이에서 ↑로 순서를 바꿔 저장한다", async () => {
    const { calls, user, form } = await openRoles();
    within(form)
      .getByRole("button", { name: /^\{기수\} 수강생 순서 옮기기/ })
      .focus();
    await user.keyboard("{ArrowUp}");
    await saveFromPreview(user, form);
    expect((await putBody(calls)).roles?.map((r) => r.key)).toEqual(["student", "staff"]);
  });

  it("쓰는 곳이 있는 역할은 확인 후 빼고 그 권한 줄도 함께 뺀다 (F133)", async () => {
    const { calls, user, form } = await openRoles();
    await user.click(within(form).getByRole("button", { name: "역할 빼기" }));
    const dialog = await screen.findByRole("dialog", { name: "역할을 뺄까요?" });
    expect(dialog).toHaveTextContent("카테고리·채널 권한 1곳도 함께 빠져요");
    await user.click(within(dialog).getByRole("button", { name: "빼기" }));
    await saveFromPreview(user, form);
    const content = await putBody(calls);
    expect(content.roles?.map((r) => r.key)).toEqual(["student"]);
    expect(content.categories?.[0]?.overwrites?.map((o) => o.role)).toEqual(["@everyone"]);
  });

  it("쓰는 곳이 없는 역할은 확인 없이 바로 뺀다", async () => {
    const { user, form } = await openRoles();
    await user.click(within(form).getByRole("button", { name: /^기수\s*수강생$/ }));
    await user.click(within(form).getByRole("button", { name: "역할 빼기" }));
    expect(screen.queryByRole("dialog", { name: "역할을 뺄까요?" })).not.toBeInTheDocument();
    expect(within(form).getByRole("list", { name: "역할 목록" })).not.toHaveTextContent("수강생");
  });
});

describe("서버 템플릿 위저드 카테고리·채널 단계 (FD-6d-2)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  async function openChannelsEdit() {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}&step=channels`);
    const form = await screen.findByRole("form", { name: "템플릿 수정" });
    return { calls, user: userEvent.setup(), form };
  }
  const saved = async (calls: { method: string; body?: unknown }[]) => {
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT");
    if (!put) throw new Error("PUT 요청이 없어요");
    // 테스트 경계: 요청 본문은 화면이 만든 수정 요청이다
    return (put.body as { content: GuildTemplateContent }).content;
  };
  const tree = (form: HTMLElement) => within(within(form).getByRole("navigation", { name: "채널 목록" }));

  it("채널 추가: 고른 카테고리 끝에 넣고 이름·주제를 넣어 저장한다 (F134)", async () => {
    const { calls, user, form } = await openChannelsEdit();
    await user.click(tree(form).getByRole("button", { name: /^운영진\s*(비공개)?$/ }));
    await user.click(within(form).getByRole("button", { name: "채널 추가" }));
    const editor = within(form).getByRole("region", { name: "채널 편집" });
    expect(within(editor).getByRole("combobox", { name: "카테고리" })).toHaveTextContent("운영진");
    await user.type(within(editor).getByLabelText("이름"), "자료실");
    await insertValue(user, within(editor).getByRole("button", { name: "채널 주제에 값 넣기" }), "{기수} 넣기");
    await saveFromPreview(user, form);
    const content = await saved(calls);
    expect(content.categories?.[0]?.channels?.at(-1)).toEqual({
      type: "TEXT",
      name: "자료실",
      topic: "{기수}",
      sync_permissions: true,
      overwrites: [],
      per_group: false,
    });
  });

  it("카테고리 밖 채널을 고른 채 채널을 추가하면 '카테고리 없음' 끝에 넣는다", async () => {
    const { calls, user, form } = await openChannelsEdit();
    await user.click(within(form).getByRole("button", { name: "채널 추가" }));
    const editor = within(form).getByRole("region", { name: "채널 편집" });
    expect(within(editor).getByRole("combobox", { name: "카테고리" })).toHaveTextContent("카테고리 없음");
    await user.click(within(editor).getByRole("radio", { name: "음성" }));
    await user.type(within(editor).getByLabelText("이름"), "라운지");
    await saveFromPreview(user, form);
    const content = await saved(calls);
    expect(content.channels?.map((c) => [c.type, c.name, c.topic])).toEqual([
      ["TEXT", "공지", "{기수} 공지"],
      ["VOICE", "라운지", null],
    ]);
  });

  it("채널의 카테고리를 바꾸면 그 카테고리 끝으로 옮긴다", async () => {
    const { calls, user, form } = await openChannelsEdit();
    const editor = within(form).getByRole("region", { name: "채널 편집" });
    await user.click(within(editor).getByRole("combobox", { name: "카테고리" }));
    await user.click(await screen.findByRole("option", { name: "운영진" }));
    await saveFromPreview(user, form);
    const content = await saved(calls);
    expect(content.channels).toEqual([]);
    expect(content.categories?.[0]?.channels?.map((c) => c.name)).toEqual(["운영-회의", "공지"]);
  });

  it("카테고리 손잡이에서 ↓로 순서를 바꾼다", async () => {
    const { calls, user, form } = await openChannelsEdit();
    tree(form).getByRole("button", { name: "운영진 순서 옮기기 (위·아래 화살표)" }).focus();
    await user.keyboard("{ArrowDown}");
    await saveFromPreview(user, form);
    const content = await saved(calls);
    expect(content.categories?.map((k) => k.key)).toEqual(["team-cat", "staff-cat"]);
  });

  it("채널이 있는 카테고리는 확인 후 빼고, 빈 카테고리는 바로 뺀다 (F134)", async () => {
    const { calls, user, form } = await openChannelsEdit();
    await user.click(tree(form).getByRole("button", { name: /^운영진\s*(비공개)?$/ }));
    await user.click(within(form).getByRole("button", { name: "카테고리 빼기" }));
    const dialog = await screen.findByRole("dialog", { name: "카테고리를 뺄까요?" });
    expect(dialog).toHaveTextContent("안의 채널 1개도 함께 빠져요");
    await user.click(within(dialog).getByRole("button", { name: "빼기" }));
    await user.click(within(form).getByRole("button", { name: "카테고리 추가" }));
    await user.click(within(form).getByRole("button", { name: "카테고리 빼기" }));
    expect(screen.queryByRole("dialog", { name: "카테고리를 뺄까요?" })).not.toBeInTheDocument();
    await saveFromPreview(user, form);
    const content = await saved(calls);
    expect(content.categories?.map((k) => k.key)).toEqual(["team-cat"]);
  });

  it("비공개로 켜면 보기 상속 역할을 허용으로, 템플릿 역할을 권한에 고른다", async () => {
    const { calls, user, form } = await openChannelsEdit();
    await user.click(tree(form).getByRole("button", { name: /^팀 공간\s*(비공개)?$/ }));
    const editor = within(form).getByRole("region", { name: "카테고리 편집" });
    await user.click(within(editor).getByRole("switch", { name: "비공개로 만들기" }));
    await user.click(within(editor).getByRole("combobox", { name: "템플릿 역할 추가" }));
    expect((await screen.findAllByRole("option")).map((o) => o.textContent)).toEqual([
      "{기수} 운영진",
      "{기수} 수강생",
    ]);
    await user.click(screen.getByRole("option", { name: "{기수} 수강생" }));
    await saveFromPreview(user, form);
    const content = await saved(calls);
    expect(content.categories?.[1]?.overwrites).toEqual([
      { role: "@everyone", view_channel: "deny", send_messages: "inherit" },
      { role: "멘토", view_channel: "allow", send_messages: "inherit" },
      { role: "student", view_channel: "allow", send_messages: "inherit" },
    ]);
  });

  it("서버 역할 이름에 변수가 있으면 추가할 수 없다", async () => {
    const { user, form } = await openChannelsEdit();
    const editor = within(form).getByRole("region", { name: "채널 편집" });
    await user.type(within(editor).getByLabelText("서버 역할 이름"), "{{기수} 캠프원");
    expect(within(editor).getByRole("button", { name: "서버 역할" })).toBeDisabled();
    expect(editor).toHaveTextContent("서버 역할 이름에는 변수를 쓸 수 없어요");
  });
});

describe("서버 템플릿 위저드 미리보기 단계 (FD-6d-3)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  const expandCalls = (calls: { method: string; body?: unknown }[]) =>
    // 테스트 경계: 요청 본문은 화면이 만든 펼쳐 보기 요청이다
    calls.filter((c) => c.method === "EXPAND").map((c) => c.body as ExpansionBody);

  it("과정의 최근 기수·기본값으로 펼쳐 채널 트리·고른 채널의 권한·볼 수 있는 역할을 보여 준다", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}&step=preview`);
    const form = await screen.findByRole("form", { name: "템플릿 수정" });
    const user = userEvent.setup();
    const roles = await within(form).findByRole("complementary", { name: "미리보기 역할" });
    expect(within(form).getByLabelText("예시 값")).toHaveTextContent("백엔드 12기 · 트랙 트랙");
    expect(expandCalls(calls)[0]).toMatchObject({
      cohort_id: COHORT,
      variables: { 트랙: "트랙" },
      groups: null,
    });
    const channels = within(form).getByRole("navigation", { name: "미리보기 채널" });
    await user.click(within(channels).getByRole("button", { name: /운영-회의/ }));
    const detail = within(form).getByRole("region", { name: "고른 채널" });
    expect(detail).toHaveTextContent("비공개");
    expect(detail).toHaveTextContent("카테고리 권한을 따라요");
    expect(within(detail).getByRole("listitem", { name: "12기 운영진" })).toHaveTextContent("보기 허용 · 보내기 허용");
    expect(within(roles).getByRole("listitem", { name: "12기 운영진" })).toBeInTheDocument();
    expect(within(roles).queryByRole("listitem", { name: "12기 수강생" })).not.toBeInTheDocument();
    expect(roles).toHaveTextContent("볼 수 있는 역할 — 1");
    // 공개 채널은 모든 역할이 본다
    await user.click(within(channels).getByRole("button", { name: /공지/ }));
    expect(within(form).getByRole("region", { name: "고른 채널" })).toHaveTextContent("모든 멤버 공개");
    expect(within(roles).getByRole("listitem", { name: "12기 수강생" })).toBeInTheDocument();
  });

  it("[예시 값 바꾸기]: 기수 없이·값을 바꿔 다시 펼친다 (템플릿에는 저장하지 않음)", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}&step=preview`);
    const form = await screen.findByRole("form", { name: "템플릿 수정" });
    const user = userEvent.setup();
    await within(form).findByRole("complementary", { name: "미리보기 역할" });
    await user.click(within(form).getByRole("button", { name: "예시 값 바꾸기" }));
    const dialog = await screen.findByRole("dialog", { name: "예시 값 바꾸기" });
    await user.click(within(dialog).getByRole("combobox", { name: "예시 기수" }));
    await user.click(await screen.findByRole("option", { name: "기수 없이 (OZ · 오즈 과정 · 1기)" }));
    await user.clear(within(dialog).getByLabelText("트랙"));
    await user.type(within(dialog).getByLabelText("트랙"), "웹");
    await user.click(within(dialog).getByRole("button", { name: "펼쳐 보기" }));
    await waitFor(() =>
      expect(expandCalls(calls).at(-1)).toMatchObject({
        cohort_id: null,
        variables: { 트랙: "웹" },
      }),
    );
    expect(within(form).getByLabelText("예시 값")).toHaveTextContent("기수 없이 (OZ · 오즈 과정 · 1기) · 트랙 웹");
    expect(await within(form).findByRole("complementary", { name: "미리보기 역할" })).toHaveTextContent("1기 운영진");
    // 바꾼 예시 값은 변경이 아니다
    expect(within(form).getByRole("button", { name: "저장" })).toBeDisabled();
  });

  it("펼친 결과에 문제가 있으면 문제 목록을 보여 주고 [저장]을 막는다", async () => {
    mockApi({ expandError: "펼친 역할 이름 '12기 1팀'이 겹칩니다. 반복 값을 다르게 입력하세요." });
    await renderRoute(`${PATH}?template=${T_COURSE}&step=info`);
    const form = await screen.findByRole("form", { name: "템플릿 수정" });
    const user = userEvent.setup();
    await user.type(within(form).getByLabelText("설명"), " 고침");
    await user.click(within(STEP_BAR(form)).getByRole("button", { name: "미리보기 단계로" }));
    const problems = await within(form).findByRole("list", { name: "펼친 결과 문제" });
    expect(problems).toHaveTextContent("펼친 역할 이름 '12기 1팀'이 겹칩니다.");
    expect(within(form).getByRole("button", { name: "저장" })).toBeDisabled();
  });
});

describe("서버 템플릿 위저드 그룹 역할·그룹마다 카테고리·채널 (FD-6f-2)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  async function openGroup(step: "roles" | "channels") {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=${T_GROUP}&step=${step}`);
    const form = await screen.findByRole("form", { name: "템플릿 수정" });
    return { calls, user: userEvent.setup(), form };
  }
  const saved = async (calls: { method: string; body?: unknown }[]) => {
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT");
    if (!put) throw new Error("PUT 요청이 없어요");
    // 테스트 경계: 요청 본문은 화면이 만든 수정 요청이다
    return (put.body as { content: GuildTemplateContent }).content;
  };
  const tree = (form: HTMLElement) => within(within(form).getByRole("navigation", { name: "채널 목록" }));

  it("역할 단계: 공통 역할·@everyone 없이 그룹 역할만, 그룹 역할은 이름·색·권한을 고친다 (F145·F148·G39)", async () => {
    const { calls, user, form } = await openGroup("roles");
    expect(within(form).queryByRole("button", { name: /역할 추가/ })).not.toBeInTheDocument();
    expect(within(form).queryByRole("button", { name: /@everyone/ })).not.toBeInTheDocument();
    // 처음엔 그룹 역할 기본값을 고른다
    expect(within(form).getByRole("region", { name: "그룹 역할 편집" })).toBeInTheDocument();
    const groupList = within(form).getByRole("list", { name: "새 그룹 기본값 목록" });
    expect(
      within(groupList)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual(["프로젝트_팀명", "프로젝트_팀명_리더"]);
    // 그룹 역할은 끌어서 옮길 수 없다
    expect(within(groupList).queryByRole("button", { name: /순서 옮기기/ })).not.toBeInTheDocument();

    await user.click(within(groupList).getByRole("button", { name: /프로젝트_팀명_리더/ }));
    const editor = within(form).getByRole("region", { name: "그룹 역할 편집" });
    expect(editor).toHaveTextContent("역할 구분리더");
    expect(within(editor).queryByRole("button", { name: "역할 빼기" })).not.toBeInTheDocument();
    const name = within(editor).getByLabelText("이름");
    expect(name).toHaveValue("프로젝트_{팀명}_리더");
    await user.clear(name);
    await user.type(name, "{{팀명} 리더");
    await user.click(within(editor).getByRole("switch", { name: "따로 표시" }));
    await user.click(within(editor).getByRole("button", { name: /^일반/ }));
    await user.click(within(editor).getByRole("checkbox", { name: "채널 보기" }));
    await saveFromPreview(user, form);
    const content = await saved(calls);
    expect(content.group?.role_kinds).toEqual([
      {
        name: "리더",
        role_name: "{팀명} 리더",
        color: null,
        hoist: true,
        mentionable: false,
        permissions: ["VIEW_CHANNEL"],
      },
    ]);
    expect(content.group?.role).toEqual(GROUP_CONTENT.group?.role);
  });

  it("만들어질 그룹 역할을 모두 보여 주고 고른 역할만 따로 설정, 기본값으로 되돌리기 (G38·F151)", async () => {
    const { calls, user, form } = await openGroup("roles");
    const list = within(form).getByRole("list", { name: "만들어질 그룹 역할 목록" });
    expect(
      within(list)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["프로젝트_1팀", "프로젝트_1팀_리더", "프로젝트_2팀", "프로젝트_2팀_리더"]);
    await user.click(within(list).getByRole("button", { name: "프로젝트_2팀_리더" }));
    const editor = within(form).getByRole("region", { name: "만들어질 그룹 역할 편집" });
    expect(editor).toHaveTextContent("기본값 따름");
    await user.click(within(editor).getByLabelText("따로 표시"));
    expect(editor).toHaveTextContent("따로 설정");
    expect(within(list).getByRole("button", { name: /프로젝트_2팀_리더/ })).toHaveTextContent("따로");
    // 그룹 역할도 따로 두었다가 되돌린다
    await user.click(within(list).getByRole("button", { name: "프로젝트_1팀" }));
    const first = within(form).getByRole("region", { name: "만들어질 그룹 역할 편집" });
    await user.click(within(first).getByLabelText("멘션 허용"));
    await user.click(within(first).getByRole("button", { name: "기본값으로 되돌리기" }));
    expect(first).toHaveTextContent("기본값 따름");
    await saveFromPreview(user, form);
    const content = await saved(calls);
    expect(content.group?.overrides).toEqual([
      {
        value: "2팀",
        role: null,
        role_kinds: [{ name: "리더", color: null, hoist: true, mentionable: false, permissions: [] }],
      },
    ]);
  });

  it("그룹 역할 이름에 그룹 변수가 없으면 역할 단계에서 알린다 (G37)", async () => {
    const { user, form } = await openGroup("roles");
    const groupList = within(form).getByRole("list", { name: "새 그룹 기본값 목록" });
    await user.click(within(groupList).getByRole("button", { name: /^프로젝트_팀명$/ }));
    const editor = within(form).getByRole("region", { name: "그룹 역할 편집" });
    await user.clear(within(editor).getByLabelText("이름"));
    await user.type(within(editor).getByLabelText("이름"), "프로젝트 팀");
    await user.click(within(form).getByRole("button", { name: "다음 · 카테고리·채널" }));
    expect(within(form).getByRole("list", { name: "구성 오류" })).toHaveTextContent(
      "그룹 역할(프로젝트 팀): 그룹마다 만드는 항목은 이름에 {팀명}이(가) 있어야 해요.",
    );
  });

  it("카테고리 추가: 메뉴에서 그룹마다를 고르고, 그 안의 채널은 고르지 않고 카테고리를 따른다 (F145)", async () => {
    const { calls, user, form } = await openGroup("channels");
    await user.click(within(form).getByRole("button", { name: "카테고리 추가" }));
    await user.click(await screen.findByRole("menuitem", { name: /^그룹마다 만들기/ }));
    let editor = within(form).getByRole("region", { name: "카테고리 편집" });
    expect(editor).toHaveTextContent("만드는 개수그룹마다");
    await user.type(within(editor).getByLabelText("이름"), "{{팀명} 회의");

    // 그룹마다 카테고리를 고른 채 [채널 추가]는 메뉴 없이 바로 넣는다
    await user.click(within(form).getByRole("button", { name: "채널 추가" }));
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    editor = within(form).getByRole("region", { name: "채널 편집" });
    expect(editor).toHaveTextContent("만드는 개수카테고리를 따라 그룹마다");
    await user.type(within(editor).getByLabelText("이름"), "회의록");

    await saveFromPreview(user, form);
    const content = await saved(calls);
    expect(content.categories?.at(-1)).toMatchObject({
      key: "cat_1",
      name: "{팀명} 회의",
      per_group: true,
      channels: [{ name: "회의록", per_group: false, sync_permissions: true }],
    });
  });

  it("공통 카테고리에 채널을 추가할 때 공통 하나를 고르면 그룹마다 카테고리로는 옮길 수 없다 (F145)", async () => {
    const { calls, user, form } = await openGroup("channels");
    await user.click(tree(form).getByRole("button", { name: /^안내$/ }));
    await user.click(within(form).getByRole("button", { name: "채널 추가" }));
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByRole("menuitem", { name: /^그룹마다 만들기/ })).toHaveTextContent(
      "팀명마다 하나씩 (예시 값으로 2개)",
    );
    await user.click(within(menu).getByRole("menuitem", { name: /^공통 하나/ }));
    const editor = within(form).getByRole("region", { name: "채널 편집" });
    expect(editor).toHaveTextContent("만드는 개수공통 하나");
    await user.type(within(editor).getByLabelText("이름"), "자료실");
    await user.click(within(editor).getByRole("combobox", { name: "카테고리" }));
    expect(await screen.findByRole("option", { name: "{팀명} 공간" })).toHaveAttribute("aria-disabled", "true");
    await user.keyboard("{Escape}");

    await saveFromPreview(user, form);
    const content = await saved(calls);
    expect(content.categories?.find((k) => k.key === "notice")?.channels?.map((c) => [c.name, c.per_group])).toEqual([
      ["공지", false],
      ["자료실", false],
    ]);
  });

  it("공통 카테고리에 그룹마다 채널을 추가하면 이름에 그룹 변수가 있어야 한다", async () => {
    const { user, form } = await openGroup("channels");
    await user.click(tree(form).getByRole("button", { name: /^안내$/ }));
    await user.click(within(form).getByRole("button", { name: "채널 추가" }));
    await user.click(await screen.findByRole("menuitem", { name: /^그룹마다 만들기/ }));
    const editor = within(form).getByRole("region", { name: "채널 편집" });
    expect(editor).toHaveTextContent("만드는 개수그룹마다");
    await user.type(within(editor).getByLabelText("이름"), "회고");
    await user.click(within(form).getByRole("button", { name: "다음 · 미리보기" }));
    expect(within(form).getByRole("list", { name: "구성 오류" })).toHaveTextContent(
      "그룹마다 만드는 항목은 이름에 {팀명}이(가) 있어야 해요.",
    );
  });

  it("기본 그룹 카테고리: 없으면 그룹마다 카테고리 맨 앞에 채우고(비공개 + 그룹 역할 보기), 뺄 수 없고 이름은 고친다 (F146·F149)", async () => {
    const { calls, user, form } = await openGroup("channels");
    const groupCats = within(tree(form).getByRole("list", { name: "그룹마다 만드는 카테고리" }));
    const first = groupCats.getAllByRole("listitem")[0]!;
    expect(within(first).getByLabelText("기본 그룹 카테고리")).toBeInTheDocument();
    expect(within(first).getByLabelText("비공개")).toBeInTheDocument();
    await user.click(within(first).getByRole("button", { name: /프로젝트-팀명/ }));
    const editor = within(form).getByRole("region", { name: "카테고리 편집" });
    expect(within(editor).queryByRole("button", { name: "카테고리 빼기" })).not.toBeInTheDocument();
    expect(editor).toHaveTextContent("기본 그룹 카테고리예요. 뺄 수 없고");
    expect(within(editor).getByRole("listitem", { name: "같은 그룹의 그룹 역할" })).toBeInTheDocument();
    await user.type(within(editor).getByLabelText("이름"), " 팀방");
    await saveFromPreview(user, form);
    const content = await saved(calls);
    expect(content.categories?.map((k) => [k.key, k.name, k.per_group])).toEqual([
      ["notice", "안내", false],
      ["group", "프로젝트-{팀명} 팀방", true],
      ["team", "{팀명} 공간", true],
    ]);
    expect(content.categories?.[1]?.overwrites).toEqual([
      { role: "@everyone", view_channel: "deny", send_messages: "inherit" },
      { role: "@group", view_channel: "allow", send_messages: "inherit" },
    ]);
  });

  it("트리는 공통 · 그룹마다 섹션으로 나누고, 끌기는 섹션 안에서만, 공통 카테고리의 그룹마다 채널은 구분선 아래 (F149)", async () => {
    const { calls, user, form } = await openGroup("channels");
    const nav = tree(form);
    const navEl = within(form).getByRole("navigation", { name: "채널 목록" });
    expect(navEl).toHaveTextContent(/^공통.*팀명마다 · 예시 2개/);
    // 공통 섹션 첫 카테고리는 위로 못 가고, 그룹마다 섹션 첫 카테고리도 공통 위로 못 간다
    await user.click(nav.getByRole("button", { name: /^안내$/ }));
    await user.click(within(form).getByRole("button", { name: "채널 추가" }));
    await user.click(await screen.findByRole("menuitem", { name: /^그룹마다 만들기/ }));
    await user.type(
      within(within(form).getByRole("region", { name: "채널 편집" })).getByLabelText("이름"),
      "{{팀명}-회고",
    );
    await user.click(nav.getByRole("button", { name: /^안내$/ }));
    await user.click(within(form).getByRole("button", { name: "채널 추가" }));
    await user.click(await screen.findByRole("menuitem", { name: /^공통 하나/ }));
    await user.type(within(within(form).getByRole("region", { name: "채널 편집" })).getByLabelText("이름"), "자료실");
    const notice = nav.getByRole("list", { name: "안내 채널" });
    expect(notice).toHaveTextContent(/공지.*자료실.*팀명마다.*팀명-회고/);
    const groupGrip = nav.getAllByRole("button", { name: /^프로젝트-\{팀명\} 순서 옮기기/ })[0]!;
    groupGrip.focus();
    await user.keyboard("{ArrowUp}");
    await saveFromPreview(user, form);
    const content = await saved(calls);
    expect(content.categories?.map((k) => k.key)).toEqual(["notice", "group", "team"]);
    expect(content.categories?.[0]?.channels?.map((c) => [c.name, c.per_group])).toEqual([
      ["공지", false],
      ["자료실", false],
      ["{팀명}-회고", true],
    ]);
  });
});
