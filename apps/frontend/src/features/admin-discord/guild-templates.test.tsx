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

function mockApi({ codes = [READ, MANAGE], scope = {} as Scope, empty = false } = {}) {
  const calls: { method: string; id?: string; query?: string }[] = [];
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
      const t = TEMPLATES.find((x) => x.id === params.template_id);
      return t
        ? HttpResponse.json(t)
        : HttpResponse.json({ error: { code: "guild_template_not_found", message: "없음" } }, { status: 404 });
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
    await user.click(within(sheet).getByRole("button", { name: "삭제" }));
    const dialog = await screen.findByRole("dialog", { name: "템플릿을 삭제할까요?" });
    await user.click(within(dialog).getByRole("button", { name: "삭제" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.method === "DELETE")).toEqual([{ method: "DELETE", id: T_COMMON }]),
    );
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "기본 서버" })).not.toBeInTheDocument());
  });

  it("과정 범위 관리자는 공통 템플릿을 지울 수 없다", async () => {
    mockApi({ scope: { is_global: false, bootcamp_ids: [BOOTCAMP] } });
    await renderRoute(`${PATH}?template=${T_COMMON}`);
    const sheet = await screen.findByRole("dialog", { name: "기본 서버" });
    // 패널이 열려 있어 표는 가려진다(hidden): 표까지 그려졌으면 권한 조회도 끝났다
    await screen.findByRole("table", { name: "서버 템플릿", hidden: true });
    expect(within(sheet).queryByRole("button", { name: "삭제" })).not.toBeInTheDocument();
  });

  it("없는 템플릿은 찾을 수 없다는 안내", async () => {
    mockApi();
    await renderRoute(`${PATH}?template=0b9e8c2a-3333-4c3d-8e9f-000000000099`);
    expect(await screen.findByText("템플릿을 찾을 수 없어요")).toBeInTheDocument();
  });
});
