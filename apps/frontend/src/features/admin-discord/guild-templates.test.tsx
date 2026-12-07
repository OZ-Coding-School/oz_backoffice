import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess, StaffCohort } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import { canManageGuildTemplate, repeatUsage, type GuildTemplate, type GuildTemplateContent } from "./guild-templates";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const BOOTCAMP = "0b9e8c2a-1111-4c3d-8e9f-000000000001";
const OTHER = "0b9e8c2a-1111-4c3d-8e9f-000000000002";
const COHORT = "0b9e8c2a-2222-4c3d-8e9f-000000000012";
const T_COMMON = "0b9e8c2a-3333-4c3d-8e9f-000000000001";
const T_COURSE = "0b9e8c2a-3333-4c3d-8e9f-000000000002";
const T_NEW = "0b9e8c2a-3333-4c3d-8e9f-000000000003";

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
  variables: [{ name: "트랙", default: null }],
  repeat_sets: [{ key: "team", label: "팀", input: "COUNT", default_count: 5, variables: [] }],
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
    {
      key: "team-role",
      name: "{번호}팀",
      color: null,
      hoist: false,
      mentionable: false,
      permissions: [],
      repeat: "team",
    },
  ],
  everyone_permissions: null,
  channels: [{ type: "TEXT", name: "공지", topic: "{기수} 공지", sync_permissions: false, overwrites: [] }],
  categories: [
    {
      key: "staff-cat",
      name: "운영진",
      overwrites: [
        { role: "@everyone", view_channel: "deny", send_messages: "inherit" },
        { role: "staff", view_channel: "allow", send_messages: "allow" },
      ],
      channels: [{ type: "TEXT", name: "운영-회의", sync_permissions: true, overwrites: [] }],
    },
    {
      key: "team-cat",
      name: "{번호}팀",
      repeat: "team",
      overwrites: [{ role: "멘토", view_channel: "allow", send_messages: "inherit" }],
      channels: [{ type: "VOICE", name: "{번호}팀-음성", sync_permissions: false, overwrites: [] }],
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
    counts: { roles: 3, categories: 2, channels: 3, repeat_sets: 1 },
    applied_cohort_count: 0,
    content: CONTENT,
    created_at: "2026-12-01T01:00:00Z",
    updated_at: "2026-12-02T01:00:00Z",
    ...extra,
  };
}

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
      const t = [...TEMPLATES, ...created].find((x) => x.id === params.template_id);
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
    http.delete(apiUrl("/api/v1/admin/discord/guild-templates/{template_id}"), ({ params }) => {
      calls.push({ method: "DELETE", id: String(params.template_id) });
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return calls;
}

const PATH = "/admin/discord/guild-templates";

describe("서버 템플릿 도우미", () => {
  it("반복 기준을 쓰는 곳은 역할·카테고리·채널을 모두 센다", () => {
    expect(repeatUsage(CONTENT, "team")).toBe(2);
    expect(repeatUsage({}, "team")).toBe(0);
  });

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
    expect(rows[0]).toHaveTextContent("기본 서버모든 과정 공통공통모든 과정역할 3 · 카테고리 2 · 채널 3—26.12.02");
    expect(rows[1]).toHaveTextContent("백엔드 서버과정백엔드역할 3 · 카테고리 2 · 채널 32개26.12.02");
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

  it("정보 탭: 기본 정보·사용자 변수·반복 기준·@everyone", async () => {
    mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}`);
    const sheet = await screen.findByRole("dialog", { name: "백엔드 서버" });
    expect(within(sheet).getByText("서버 템플릿 · 백엔드")).toBeInTheDocument();
    expect(within(sheet).getByRole("listitem", { name: "트랙" })).toHaveTextContent(
      "{트랙}기본값 없음 (적용할 때 꼭 입력)",
    );
    expect(within(sheet).getByRole("listitem", { name: "팀" })).toHaveTextContent(
      "팀개수 반복2곳에서 씀{번호}로 이름을 바꿔요 · 기본 5개",
    );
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
    ).toEqual(["기수 운영진", "기수 수강생", "번호팀반복"]);
    expect(within(sheet).getByText("관리자")).toBeInTheDocument();
    await userEvent.setup().click(within(list).getByRole("button", { name: "번호팀반복" }));
    expect(within(sheet).getByText("반복 · 팀")).toBeInTheDocument();
    expect(within(sheet).getByText("켠 권한이 없어요.")).toBeInTheDocument();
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
    await user.click(within(tree).getByRole("button", { name: "번호팀-음성" }));
    expect(within(sheet).getByText("카테고리와 함께 반복 · 팀")).toBeInTheDocument();
    await user.click(within(tree).getByRole("button", { name: "번호팀반복" }));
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

describe("서버 템플릿 편집 (FD-6b-1)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  it("[템플릿 추가]: 이름·범위·변수·반복 기준·@everyone을 넣고 만들면 POST 후 새 템플릿 패널", async () => {
    const calls = mockApi();
    await renderRoute(PATH);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("link", { name: "템플릿 추가" }));
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    await user.type(within(form).getByLabelText("이름"), "새 서버");
    await user.click(within(form).getByRole("combobox", { name: "범위" }));
    await user.click(await screen.findByRole("option", { name: "백엔드" }));
    await user.click(within(form).getByRole("button", { name: "변수 추가" }));
    const variable = within(form).getByRole("group", { name: "사용자 변수 1" });
    await user.type(within(variable).getByLabelText("변수 이름"), "트랙");
    await user.type(within(variable).getByLabelText("기본값"), "웹");
    await user.click(within(form).getByRole("button", { name: "반복 기준 추가" }));
    const repeat = within(form).getByRole("group", { name: "반복 기준 1" });
    await user.type(within(repeat).getByLabelText("반복 기준 이름"), "스터디");
    await user.click(within(repeat).getByRole("radio", { name: "목록 적용" }));
    await user.type(within(repeat).getByLabelText("스터디 기준 변수 이름"), "스터디명{Enter}");
    await user.click(within(form).getByRole("radio", { name: "정해서 적용" }));
    await user.click(within(form).getByRole("button", { name: /^일반/ }));
    await user.click(within(form).getByRole("checkbox", { name: "채널 보기" }));
    await user.click(within(form).getByRole("button", { name: "만들기" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.method === "POST")).toEqual([
        {
          method: "POST",
          body: {
            name: "새 서버",
            description: null,
            bootcamp_id: BOOTCAMP,
            content: {
              variables: [{ name: "트랙", default: "웹" }],
              repeat_sets: [
                { key: "repeat_1", label: "스터디", input: "NAMES", default_count: 1, variables: ["스터디명"] },
              ],
              roles: [],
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

  it("추가: 이름·범위를 넣지 않으면 서버에 보내지 않고 알린다", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=new`);
    const user = userEvent.setup();
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    await user.click(within(form).getByRole("button", { name: "만들기" }));
    const errors = within(form).getByRole("list", { name: "구성 오류" });
    expect(errors).toHaveTextContent("템플릿 이름을 입력하세요.");
    expect(errors).toHaveTextContent("범위(과정 또는 공통)를 고르세요.");
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("과정 범위 관리자는 범위에 공통이 없다", async () => {
    mockApi({ scope: { is_global: false, bootcamp_ids: [BOOTCAMP] } });
    await renderRoute(`${PATH}?template=new`);
    const user = userEvent.setup();
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    await user.click(within(form).getByRole("combobox", { name: "범위" }));
    expect((await screen.findAllByRole("option")).map((o) => o.textContent)).toEqual(["백엔드"]);
  });

  it("복제: 같은 구성 · 이름 '… 사본'으로 수정 모드를 연다", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}`);
    const sheet = await screen.findByRole("dialog", { name: "백엔드 서버" });
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("button", { name: "더보기" }));
    await user.click(await screen.findByRole("menuitem", { name: "복제" }));
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    expect(within(form).getByLabelText("이름")).toHaveValue("백엔드 서버 사본");
    expect(within(form).getByRole("combobox", { name: "범위" })).toHaveTextContent("백엔드");
    await user.click(within(form).getByRole("button", { name: "만들기" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "POST")).toHaveLength(1));
    const body = calls.find((c) => c.method === "POST")!.body as { content: GuildTemplateContent };
    expect(body.content.roles?.map((r) => r.key)).toEqual(["staff", "student", "team-role"]);
    expect(body.content.categories?.map((c) => c.key)).toEqual(["staff-cat", "team-cat"]);
  });

  it("수정: 서버의 구성 오류를 목록으로 보여 주고, 고친 뒤 저장하면 조회로 돌아간다", async () => {
    const calls = mockApi({ saveError: "역할 1번째: 이름 오류 / 카테고리 2번째: 반복 변수 없음" });
    await renderRoute(`${PATH}?template=${T_COURSE}`);
    const sheet = await screen.findByRole("dialog", { name: "백엔드 서버" });
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("button", { name: "수정" }));
    const form = await screen.findByRole("form", { name: "템플릿 수정" });
    expect(within(form).getByRole("button", { name: "저장" })).toBeDisabled();
    const name = within(form).getByLabelText("이름");
    await user.clear(name);
    await user.type(name, "백엔드 서버 v2");
    await user.click(within(form).getByRole("button", { name: "저장" }));
    const errors = await within(form).findByRole("list", { name: "구성 오류" });
    expect(
      within(errors)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual(["역할 1번째: 이름 오류", "카테고리 2번째: 반복 변수 없음"]);
    expect(calls.find((c) => c.method === "PUT")?.id).toBe(T_COURSE);
  });

  it("수정: 쓰는 곳이 있는 반복 기준은 뺄 수 없다", async () => {
    mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}`);
    const sheet = await screen.findByRole("dialog", { name: "백엔드 서버" });
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("button", { name: "수정" }));
    const form = await screen.findByRole("form", { name: "템플릿 수정" });
    expect(within(form).getByRole("button", { name: "팀 반복 기준 빼기" })).toBeDisabled();
  });

  it("수정: 바꾼 뒤 [취소]하면 버릴지 묻고, 버리면 조회로 돌아간다", async () => {
    mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}`);
    const sheet = await screen.findByRole("dialog", { name: "백엔드 서버" });
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("button", { name: "수정" }));
    const form = await screen.findByRole("form", { name: "템플릿 수정" });
    await user.type(within(form).getByLabelText("설명"), "메모");
    await user.click(within(form).getByRole("button", { name: "취소" }));
    const dialog = await screen.findByRole("dialog", { name: "저장하지 않은 변경이 있어요" });
    await user.click(within(dialog).getByRole("button", { name: "버리고 그만두기" }));
    expect(await screen.findByRole("dialog", { name: "백엔드 서버" })).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "템플릿 수정" })).not.toBeInTheDocument();
  });
});

describe("서버 템플릿 역할 탭 편집 (FD-6b-2)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  async function openRolesEdit() {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}&tab=roles`);
    const sheet = await screen.findByRole("dialog", { name: "백엔드 서버" });
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("button", { name: "수정" }));
    const form = await screen.findByRole("form", { name: "템플릿 수정" });
    return { calls, user, form };
  }
  const putBody = (calls: { method: string; body?: unknown }[]) => {
    const put = calls.find((c) => c.method === "PUT");
    if (!put) throw new Error("PUT 요청이 없어요");
    // 테스트 경계: 요청 본문은 화면이 만든 수정 요청이다
    return (put.body as { content: GuildTemplateContent }).content;
  };

  it("역할 추가: 변수 칩으로 이름을 넣고 권한을 바꿔 저장하면 맨 아래에 새 역할", async () => {
    const { calls, user, form } = await openRolesEdit();
    await user.click(within(form).getByRole("button", { name: "역할 추가" }));
    const editor = within(form).getByRole("region", { name: "역할 편집" });
    expect(within(editor).getByRole("heading", { name: "새 역할" })).toBeInTheDocument();
    await user.click(within(editor).getByRole("button", { name: "+ {기수}" }));
    await user.type(within(editor).getByLabelText("이름"), " 멘토");
    await user.click(within(editor).getByRole("button", { name: /^텍스트/ }));
    await user.click(within(editor).getByRole("checkbox", { name: "메시지 보내기" }));
    await user.click(within(form).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(putBody(calls).roles?.at(-1)).toEqual({
      key: "role_1",
      name: "{기수} 멘토",
      color: null,
      hoist: false,
      mentionable: false,
      permissions: ["VIEW_CHANNEL"],
      repeat: null,
    });
  });

  it("반복 역할 이름에 반복 변수가 없으면 보내지 않고 알린다", async () => {
    const { calls, user, form } = await openRolesEdit();
    await user.click(within(form).getByRole("button", { name: /^번호\s*팀\s*반복$/ }));
    const name = within(form).getByLabelText("이름");
    await user.clear(name);
    await user.type(name, "팀원");
    await user.click(within(form).getByRole("button", { name: "저장" }));
    expect(within(form).getByRole("list", { name: "구성 오류" })).toHaveTextContent(
      "역할 3번째(팀원): 반복 항목은 이름에 반복 변수({번호} 또는 기준 변수)가 있어야 해요.",
    );
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });

  it("쓸 수 없는 변수가 있으면 알린다 (반복하지 않는 역할의 {번호})", async () => {
    const { user, form } = await openRolesEdit();
    const name = within(form).getByLabelText("이름");
    await user.type(name, " {{번호}");
    await user.click(within(form).getByRole("button", { name: "저장" }));
    expect(within(form).getByRole("list", { name: "구성 오류" })).toHaveTextContent("쓸 수 없는 변수가 있어요: {번호}");
  });

  it("손잡이에서 ↑로 순서를 바꿔 저장한다", async () => {
    const { calls, user, form } = await openRolesEdit();
    within(form)
      .getByRole("button", { name: /^\{기수\} 수강생 순서 옮기기/ })
      .focus();
    await user.keyboard("{ArrowUp}");
    await user.click(within(form).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(putBody(calls).roles?.map((r) => r.key)).toEqual(["student", "staff", "team-role"]);
  });

  it("쓰는 곳이 있는 역할은 확인 후 빼고 그 권한 줄도 함께 뺀다 (F133)", async () => {
    const { calls, user, form } = await openRolesEdit();
    await user.click(within(form).getByRole("button", { name: "역할 빼기" }));
    const dialog = await screen.findByRole("dialog", { name: "역할을 뺄까요?" });
    expect(dialog).toHaveTextContent("카테고리·채널 권한 1곳도 함께 빠져요");
    await user.click(within(dialog).getByRole("button", { name: "빼기" }));
    await user.click(within(form).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const content = putBody(calls);
    expect(content.roles?.map((r) => r.key)).toEqual(["student", "team-role"]);
    expect(content.categories?.[0]?.overwrites?.map((o) => o.role)).toEqual(["@everyone"]);
  });

  it("쓰는 곳이 없는 역할은 확인 없이 바로 뺀다", async () => {
    const { user, form } = await openRolesEdit();
    await user.click(within(form).getByRole("button", { name: /^기수\s*수강생$/ }));
    await user.click(within(form).getByRole("button", { name: "역할 빼기" }));
    expect(screen.queryByRole("dialog", { name: "역할을 뺄까요?" })).not.toBeInTheDocument();
    expect(within(form).getByRole("list", { name: "역할 목록" })).not.toHaveTextContent("수강생");
  });

  it("반복으로 만들기: 그 자리에서 새 반복 기준을 만들어 고른다", async () => {
    const { calls, user, form } = await openRolesEdit();
    await user.click(within(form).getByRole("button", { name: /^기수\s*수강생$/ }));
    await user.click(within(form).getByRole("switch", { name: "반복으로 만들기" }));
    await user.click(within(form).getByRole("combobox", { name: "반복 기준" }));
    await user.click(await screen.findByRole("option", { name: "+ 새 반복 기준 만들기" }));
    const dialog = await screen.findByRole("dialog", { name: "새 반복 기준" });
    await user.type(within(dialog).getByLabelText("이름"), "스터디");
    await user.click(within(dialog).getByRole("radio", { name: "목록 적용" }));
    await user.type(within(dialog).getByLabelText("스터디 기준 변수 이름"), "스터디명{Enter}");
    await user.click(within(dialog).getByRole("button", { name: "만들기" }));
    const name = within(form).getByLabelText("이름");
    await user.clear(name);
    await user.click(within(form).getByRole("button", { name: "+ {스터디명}" }));
    await user.click(within(form).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const content = putBody(calls);
    expect(content.repeat_sets?.at(-1)).toEqual({
      key: "repeat_1",
      label: "스터디",
      input: "NAMES",
      default_count: 1,
      variables: ["스터디명"],
    });
    expect(content.roles?.find((r) => r.key === "student")).toMatchObject({ name: "{스터디명}", repeat: "repeat_1" });
  });
});

describe("서버 템플릿 채널 탭 편집 (FD-6b-3)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  async function openChannelsEdit() {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=${T_COURSE}&tab=channels`);
    const sheet = await screen.findByRole("dialog", { name: "백엔드 서버" });
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("button", { name: "수정" }));
    const form = await screen.findByRole("form", { name: "템플릿 수정" });
    return { calls, user, form };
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
    const topic = within(editor).getByRole("group", { name: "채널 주제에 변수 넣기" });
    await user.click(within(topic).getByRole("button", { name: "+ {기수}" }));
    await user.click(within(form).getByRole("button", { name: "저장" }));
    const content = await saved(calls);
    expect(content.categories?.[0]?.channels?.at(-1)).toEqual({
      type: "TEXT",
      name: "자료실",
      topic: "{기수}",
      sync_permissions: true,
      overwrites: [],
      repeat: null,
    });
  });

  it("카테고리 밖 채널을 고른 채 채널을 추가하면 '카테고리 없음' 끝에 넣는다", async () => {
    const { calls, user, form } = await openChannelsEdit();
    await user.click(within(form).getByRole("button", { name: "채널 추가" }));
    const editor = within(form).getByRole("region", { name: "채널 편집" });
    expect(within(editor).getByRole("combobox", { name: "카테고리" })).toHaveTextContent("카테고리 없음");
    await user.click(within(editor).getByRole("radio", { name: "음성" }));
    await user.type(within(editor).getByLabelText("이름"), "라운지");
    await user.click(within(form).getByRole("button", { name: "저장" }));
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
    await user.click(within(form).getByRole("button", { name: "저장" }));
    const content = await saved(calls);
    expect(content.channels).toEqual([]);
    expect(content.categories?.[0]?.channels?.map((c) => c.name)).toEqual(["운영-회의", "공지"]);
  });

  it("카테고리 손잡이에서 ↓로 순서를 바꾼다", async () => {
    const { calls, user, form } = await openChannelsEdit();
    tree(form).getByRole("button", { name: "운영진 순서 옮기기 (위·아래 화살표)" }).focus();
    await user.keyboard("{ArrowDown}");
    await user.click(within(form).getByRole("button", { name: "저장" }));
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
    await user.click(within(form).getByRole("button", { name: "저장" }));
    const content = await saved(calls);
    expect(content.categories?.map((k) => k.key)).toEqual(["team-cat"]);
  });

  it("비공개로 켜면 보기 상속 역할을 허용으로, 반복 카테고리에는 같은 반복의 역할을 고를 수 있다", async () => {
    const { calls, user, form } = await openChannelsEdit();
    await user.click(tree(form).getByRole("button", { name: /^번호\s*팀\s*(비공개)?\s*반복$/ }));
    const editor = within(form).getByRole("region", { name: "카테고리 편집" });
    await user.click(within(editor).getByRole("switch", { name: "비공개로 만들기" }));
    await user.click(within(editor).getByRole("combobox", { name: "템플릿 역할 추가" }));
    expect((await screen.findAllByRole("option")).map((o) => o.textContent)).toEqual([
      "{기수} 운영진",
      "{기수} 수강생",
      "{번호}팀 (같은 반복의 역할)",
    ]);
    await user.click(screen.getByRole("option", { name: "{번호}팀 (같은 반복의 역할)" }));
    await user.click(within(form).getByRole("button", { name: "저장" }));
    const content = await saved(calls);
    expect(content.categories?.[1]?.overwrites).toEqual([
      { role: "@everyone", view_channel: "deny", send_messages: "inherit" },
      { role: "멘토", view_channel: "allow", send_messages: "inherit" },
      { role: "team-role", view_channel: "allow", send_messages: "inherit" },
    ]);
  });

  it("서버 역할 이름에 변수가 있으면 추가할 수 없다", async () => {
    const { user, form } = await openChannelsEdit();
    const editor = within(form).getByRole("region", { name: "채널 편집" });
    await user.type(within(editor).getByLabelText("서버 역할 이름"), "{{기수} 캠프원");
    expect(within(editor).getByRole("button", { name: "서버 역할" })).toBeDisabled();
    expect(editor).toHaveTextContent("서버 역할 이름에는 변수를 쓸 수 없어요");
  });

  it("반복 카테고리 안 채널을 따로 반복하면 저장 전에 알린다", async () => {
    const { calls, user, form } = await openChannelsEdit();
    await user.click(tree(form).getByRole("button", { name: /^운영-회의\s*(비공개)?$/ }));
    const editor = within(form).getByRole("region", { name: "채널 편집" });
    await user.click(within(editor).getByRole("switch", { name: "반복으로 만들기" }));
    await user.click(tree(form).getByRole("button", { name: /^운영진\s*(비공개)?$/ }));
    await user.click(
      within(within(form).getByRole("region", { name: "카테고리 편집" })).getByRole("switch", {
        name: "반복으로 만들기",
      }),
    );
    await user.click(within(form).getByRole("button", { name: "저장" }));
    expect(within(form).getByRole("list", { name: "구성 오류" })).toHaveTextContent(
      "카테고리 1번째(운영진): 반복 카테고리 안 채널은 따로 반복할 수 없어요.",
    );
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });
});
