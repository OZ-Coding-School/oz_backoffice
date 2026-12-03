import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess, StaffCohort } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import { splitBody, type MessagePreviewRequest, type MessageTemplate } from "./message-templates";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const BOOTCAMP = "0b9e8c2a-1111-4c3d-8e9f-000000000001";
const COHORT = "0b9e8c2a-2222-4c3d-8e9f-000000000012";
const T_ALL = "0b9e8c2a-3333-4c3d-8e9f-000000000001";
const T_COURSE = "0b9e8c2a-3333-4c3d-8e9f-000000000002";
const T_COHORT = "0b9e8c2a-3333-4c3d-8e9f-000000000003";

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

function template(id: string, name: string, extra: Partial<MessageTemplate> = {}): MessageTemplate {
  return {
    id,
    scope: "ALL",
    bootcamp_id: null,
    cohort_id: null,
    bootcamp_name: null,
    cohort_number: null,
    name,
    description: null,
    category: "ETC",
    body: "{기수} 여러분 안녕하세요",
    variables: [],
    created_at: "2026-12-01T01:00:00Z",
    updated_at: "2026-12-02T01:00:00Z",
    ...extra,
  };
}

const TEMPLATES = [
  template(T_ALL, "주간 안내", { category: "SCHEDULE_NOTICE", description: "매주 월요일" }),
  template(T_COURSE, "개강 공지", { scope: "BOOTCAMP", bootcamp_id: BOOTCAMP, bootcamp_name: "백엔드" }),
  template(T_COHORT, "만족도 설문", {
    scope: "COHORT",
    cohort_id: COHORT,
    bootcamp_name: "백엔드",
    cohort_number: 12,
    category: "WEEKLY_SATISFACTION",
    body: "{기수 역할} 설문: {설문 링크} {{참고}}",
    variables: [
      { name: "설문 링크", type: "URL", input: "COHORT", default: null, options: [], description: "구글 폼" },
    ],
  }),
];

function access(scope: Partial<StaffAccess["permissions"][number]>, codes: string[]): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [], ...scope })),
    cohorts: COHORTS,
  };
}

const READ = "discord.message_template.read";
const MANAGE = "discord.message_template.manage";

function mockApi({ codes = [READ, MANAGE], scope = {} as Partial<StaffAccess["permissions"][number]> } = {}) {
  const calls: { method: string; id?: string; query?: string; body?: unknown }[] = [];
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(access(scope, codes))),
    http.get(apiUrl("/api/v1/admin/discord/message-templates"), ({ request }) => {
      const url = new URL(request.url);
      calls.push({ method: "LIST", query: url.searchParams.toString() });
      const s = url.searchParams.get("scope");
      const items = TEMPLATES.filter((t) => !s || t.scope === s);
      return HttpResponse.json({
        items,
        total: items.length,
        limit: 50,
        offset: 0,
        counts: { ALL: 1, BOOTCAMP: 1, COHORT: 1 },
      });
    }),
    http.get(apiUrl("/api/v1/admin/discord/message-templates/{template_id}"), ({ params }) => {
      const t = TEMPLATES.find((x) => x.id === params.template_id);
      return t
        ? HttpResponse.json(t)
        : HttpResponse.json({ error: { code: "message_template_not_found", message: "없음" } }, { status: 404 });
    }),
    http.get(apiUrl("/api/v1/admin/discord/message-variables"), () =>
      HttpResponse.json({
        variables: [
          { name: "기수", kind: "COHORT", value_kind: "TEXT", description: "예: 3기" },
          { name: "발송일", kind: "SEND_TIME", value_kind: "DATE", description: "예: 10월 23일" },
          { name: "조교", kind: "STAFF", value_kind: "MENTION", description: "조교 태그" },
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
      const link = body.target_values?.["설문 링크"];
      const text = `<@&role:백엔드 12기> **${body.body.length}자** 설문: ${link ?? "{설문 링크}"} <@222>`;
      return HttpResponse.json({
        errors: [],
        body: text,
        length: text.length,
        missing: link ? [] : ["설문 링크"],
        too_long: false,
        mentions: { roles: ["백엔드 12기"], channels: [], users: ["222"], user_names: { "222": "김조교" } },
        warnings: [],
      });
    }),
    http.post(apiUrl("/api/v1/admin/discord/message-templates"), async ({ request }) => {
      const body = await request.json();
      calls.push({ method: "POST", body });
      return HttpResponse.json(template(T_ALL, "새 템플릿"), { status: 201 });
    }),
    http.put(apiUrl("/api/v1/admin/discord/message-templates/{template_id}"), async ({ params, request }) => {
      const body = await request.json();
      calls.push({ method: "PUT", id: String(params.template_id), body });
      return HttpResponse.json(TEMPLATES[2]);
    }),
    http.delete(apiUrl("/api/v1/admin/discord/message-templates/{template_id}"), ({ params }) => {
      calls.push({ method: "DELETE", id: String(params.template_id) });
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return calls;
}

const PATH = "/admin/discord/message-templates";

describe("splitBody", () => {
  it("변수와 글자를 나누고 {{ }}는 중괄호 글자로 둔다", () => {
    expect(splitBody("{기수} 안녕 {{예}} {개강일:M/D}")).toEqual([
      { text: "기수", variable: true },
      { text: " 안녕 {예} ", variable: false },
      { text: "개강일:M/D", variable: true },
    ]);
    expect(splitBody("닫지 않은 {괄호")).toEqual([{ text: "닫지 않은 {괄호", variable: false }]);
  });
});

describe("디스코드 › 메시지 템플릿 (FD-3a)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  it("범위 탭 건수와 표: 범위 배지·과정·기수·분류·변수 수", async () => {
    mockApi();
    await renderRoute(PATH);
    const table = await screen.findByRole("table", { name: "메시지 템플릿" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((r) => r.getAttribute("aria-label"))).toEqual(["주간 안내", "개강 공지", "만족도 설문"]);
    expect(rows[0]).toHaveTextContent("주간 안내매주 월요일공통모든 과정일정 공지—26.12.02");
    expect(rows[2]).toHaveTextContent("만족도 설문기수백엔드 12기주간 운영만족도1개");
    const tabs = screen.getByRole("navigation", { name: "범위" });
    expect(within(tabs).getByRole("link", { name: "전체 보기 3" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: "기수 1" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /템플릿 추가/ })).toBeInTheDocument();
  });

  it("기수를 고른 주소는 그 기수의 기수 템플릿만 요청한다", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?cohort=${COHORT}&scope=COHORT&q=만족`);
    await screen.findByRole("table", { name: "메시지 템플릿" });
    const query = new URLSearchParams(calls.find((c) => c.method === "LIST")!.query);
    expect(Object.fromEntries(query)).toEqual({
      limit: "50",
      offset: "0",
      scope: "COHORT",
      cohort_id: COHORT,
      q: "만족",
    });
  });

  it("패널 조회: 기본 정보·본문(변수 칩)·사용자 변수", async () => {
    mockApi();
    await renderRoute(`${PATH}?template=${T_COHORT}`);
    const sheet = await screen.findByRole("dialog", { name: "만족도 설문" });
    expect(within(sheet).getByText("메시지 템플릿 · 백엔드 12기")).toBeInTheDocument();
    const body = within(sheet).getByRole("region", { name: "본문" });
    // 본문은 미리보기가 먼저, [원문]은 변수 칩이 보이는 원래 본문
    expect(within(body).getByRole("radio", { name: "미리보기" })).toBeChecked();
    await userEvent.setup().click(within(body).getByRole("radio", { name: "원문" }));
    expect(body).toHaveTextContent("기수 역할 설문: 설문 링크 {참고}");
    const vars = within(sheet).getByRole("list", { name: "사용자 변수" });
    expect(within(vars).getByRole("listitem", { name: "설문 링크" })).toHaveTextContent(
      "{설문 링크}링크대상 기수별구글 폼기본값없음 (작업에서 꼭 입력)",
    );
  });

  it("[템플릿 추가]: 기수 필터면 기수 범위로 시작, 칩으로 변수 넣기, 변수 추가 후 만들기", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?cohort=${COHORT}&template=new`);
    const user = userEvent.setup();
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    expect(within(form).getByRole("radio", { name: "기수" })).toBeChecked();
    await user.type(within(form).getByLabelText("이름"), "과제 안내");
    const body = within(form).getByRole("textbox", { name: "본문" });
    await user.type(body, "안녕하세요 ");
    await user.click(await within(form).findByRole("button", { name: "기수 넣기" }));
    await user.click(within(form).getByRole("button", { name: "변수 추가" }));
    const card = within(form).getByRole("group", { name: "새 변수 1" });
    await user.type(within(card).getByLabelText("이름"), "마감일");
    await user.click(within(form).getByRole("button", { name: "마감일 넣기" }));
    await user.click(within(form).getByRole("button", { name: "만들기" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.method === "POST")).toEqual([
        {
          method: "POST",
          body: {
            name: "과제 안내",
            category: "ETC",
            description: null,
            body: "안녕하세요 {기수}{마감일}",
            variables: [{ name: "마감일", type: "TEXT", input: "TASK", default: null, options: [], description: null }],
            bootcamp_id: null,
            cohort_id: COHORT,
          },
        },
      ]),
    );
  });

  it("선택지 변수는 선택지가 있어야 하고, 이름이 비면 보내지 않는다", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=new`);
    const user = userEvent.setup();
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    await user.type(within(form).getByLabelText("이름"), "x");
    fireEvent.change(within(form).getByRole("textbox", { name: "본문" }), { target: { value: "본문" } });
    await user.click(within(form).getByRole("button", { name: "변수 추가" }));
    await user.click(within(form).getByRole("button", { name: "만들기" }));
    expect(await within(form).findByText("변수 이름을 입력하세요.")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("[수정]은 통째로 PUT, [삭제]는 확인 후 패널을 닫는다", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?template=${T_COHORT}`);
    const user = userEvent.setup();
    const sheet = await screen.findByRole("dialog", { name: "만족도 설문" });
    await user.click(within(sheet).getByRole("button", { name: "수정" }));
    const form = within(sheet).getByRole("form", { name: "만족도 설문 수정" });
    const name = within(form).getAllByLabelText("이름")[0]!; // 첫 칸이 템플릿 이름, 뒤는 변수 카드
    await user.clear(name);
    await user.type(name, "주간 설문");
    await user.click(within(form).getByRole("button", { name: "저장" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.method === "PUT")).toEqual([
        {
          method: "PUT",
          id: T_COHORT,
          body: {
            name: "주간 설문",
            category: "WEEKLY_SATISFACTION",
            description: null,
            body: "{기수 역할} 설문: {설문 링크} {{참고}}",
            variables: [
              { name: "설문 링크", type: "URL", input: "COHORT", default: null, options: [], description: "구글 폼" },
            ],
          },
        },
      ]),
    );

    await user.click(await within(sheet).findByRole("button", { name: "삭제" }));
    const dialog = await screen.findByRole("dialog", { name: "템플릿을 삭제할까요?" });
    await user.click(within(dialog).getByRole("button", { name: "삭제" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.method === "DELETE")).toEqual([{ method: "DELETE", id: T_COHORT }]),
    );
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "만족도 설문" })).not.toBeInTheDocument());
  });

  it("기수 범위 권한이면 공통 템플릿은 [수정]이 없고 추가 범위는 기수만", async () => {
    mockApi({ scope: { is_global: false, cohort_ids: [COHORT] } });
    await renderRoute(`${PATH}?template=${T_ALL}`);
    const sheet = await screen.findByRole("dialog", { name: "주간 안내" });
    expect(within(sheet).queryByRole("button", { name: "수정" })).not.toBeInTheDocument();

    await renderRoute(`${PATH}?template=new`);
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    expect(
      within(within(form).getByRole("radiogroup", { name: "범위" }))
        .getAllByRole("radio")
        .map((r) => r.getAttribute("aria-label") ?? r.textContent),
    ).toEqual(["기수"]);
  });

  it("조회 권한만 있으면 [템플릿 추가]·[수정]·[삭제]가 없다", async () => {
    mockApi({ codes: [READ] });
    await renderRoute(`${PATH}?template=${T_COURSE}`);
    const sheet = await screen.findByRole("dialog", { name: "개강 공지" });
    expect(within(sheet).queryByRole("button", { name: "수정" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /템플릿 추가/ })).not.toBeInTheDocument();
  });

  it("패널 본문 미리보기: 기수·발송 시점으로 치환한 본문을 디스코드 메시지 모양으로, 값을 넣으면 다시 요청", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-03T06:30:00Z"));
    const calls = mockApi();
    await renderRoute(`${PATH}?template=${T_COHORT}`);
    const user = userEvent.setup();
    const sheet = await screen.findByRole("dialog", { name: "만족도 설문" });
    const message = await within(sheet).findByRole("article", { name: "디스코드 메시지 미리보기" });
    expect(message).toHaveTextContent("OZ 봇앱오늘 오후 3:30@백엔드 12기 26자 설문: {설문 링크} @김조교");
    expect(within(message).getByText("26자").tagName).toBe("STRONG");
    expect(within(sheet).getByRole("alert")).toHaveTextContent("{설문 링크} — 값이 없어 변수 이름 그대로 보여요.");
    expect(calls.find((c) => c.method === "PREVIEW")?.body).toEqual({
      body: TEMPLATES[2]!.body,
      variables: TEMPLATES[2]!.variables,
      values: {},
      target_values: {},
      cohort_id: COHORT,
      at: "2026-12-03T15:30:00+09:00",
    });

    await user.type(within(sheet).getByLabelText("설문 링크 값"), "https://forms.gle/x");
    await waitFor(() =>
      expect(within(sheet).getByRole("link", { name: "https://forms.gle/x" })).toHaveAttribute(
        "href",
        "https://forms.gle/x",
      ),
    );
    expect(calls.filter((c) => c.method === "PREVIEW").at(-1)?.body).toMatchObject({
      target_values: { "설문 링크": "https://forms.gle/x" },
    });
    vi.useRealTimers();
  });

  it("편집 중 본문 [미리보기]는 저장하지 않은 본문으로 보여 준다", async () => {
    const calls = mockApi();
    await renderRoute(`${PATH}?cohort=${COHORT}&template=new`);
    const user = userEvent.setup();
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    fireEvent.change(within(form).getByRole("textbox", { name: "본문" }), { target: { value: "# 공지 {기수}" } });
    const bodySection = within(form).getByRole("region", { name: "본문" });
    expect(within(bodySection).getByRole("radio", { name: "편집" })).toBeChecked();
    await user.click(within(bodySection).getByRole("radio", { name: "미리보기" }));
    await within(form).findByRole("article", { name: "디스코드 메시지 미리보기" });
    expect(calls.find((c) => c.method === "PREVIEW")?.body).toMatchObject({ body: "# 공지 {기수}", cohort_id: COHORT });
    expect(within(bodySection).queryByRole("textbox", { name: "본문" })).not.toBeInTheDocument();
  });
});

describe("메시지 템플릿 본문 도우미 (FD-3b)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  function mockGuilds() {
    server.use(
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
              cohort: { id: COHORT, bootcamp_id: BOOTCAMP, bootcamp_name: "백엔드", cohort_number: 12 },
            },
          ],
        }),
      ),
      http.get(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/roles"), () =>
        HttpResponse.json({
          items: [
            {
              id: "r1",
              name: "BE 12기",
              color: "#3366ff",
              hoist: false,
              mentionable: true,
              managed: false,
              is_everyone: false,
              position: 2,
              permissions: [],
              manageable: true,
            },
            {
              id: "g12",
              name: "@everyone",
              color: null,
              hoist: false,
              mentionable: false,
              managed: false,
              is_everyone: true,
              position: 0,
              permissions: [],
              manageable: false,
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
                  name: "공지사항",
                  position: 0,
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
    );
  }

  it("날짜 칩은 작은 창에서 계산·형식을 골라 넣는다", async () => {
    mockApi();
    await renderRoute(`${PATH}?cohort=${COHORT}&template=new`);
    const user = userEvent.setup();
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    await user.click(await within(form).findByRole("button", { name: "발송일 넣기" }));
    const pop = await screen.findByRole("dialog", { name: "발송일 넣기" });
    expect(within(pop).getByLabelText("넣을 글자")).toHaveTextContent("{발송일}");
    await user.click(within(pop).getByRole("radio", { name: "날짜 계산" }));
    const n = within(pop).getByLabelText("며칠·몇 주");
    await user.clear(n);
    await user.type(n, "2");
    await user.click(within(pop).getByRole("radio", { name: "M/D(요일)" }));
    expect(within(pop).getByLabelText("넣을 글자")).toHaveTextContent("{발송일+2주:M/D(요일)}");
    await user.clear(n);
    expect(within(pop).getByRole("button", { name: "넣기" })).toBeDisabled();
    await user.type(n, "3");
    await user.click(within(pop).getByRole("radio", { name: "D-day" }));
    expect(within(pop).getByLabelText("넣을 글자")).toHaveTextContent("{D-day:발송일}");
    await user.click(within(pop).getByRole("button", { name: "넣기" }));
    expect(within(form).getByRole("textbox", { name: "본문" })).toHaveValue("{D-day:발송일}");
  });

  it("멘션 칩은 템플릿 기수의 서버 역할·채널에서 고르거나 직접 입력한다", async () => {
    mockApi({ codes: [READ, MANAGE, "discord.guild.read"] });
    mockGuilds();
    await renderRoute(`${PATH}?cohort=${COHORT}&template=new`);
    const user = userEvent.setup();
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    await user.click(await within(form).findByRole("button", { name: "역할 멘션 넣기" }));
    let pop = await screen.findByRole("dialog", { name: "역할 멘션 넣기" });
    expect(within(pop).getByRole("combobox", { name: "서버" })).toHaveTextContent("백엔드 12기 · 백엔드 12기 서버");
    const roles = await within(pop).findByRole("list", { name: "역할" });
    expect(within(roles).queryByText("@everyone")).not.toBeInTheDocument();
    await user.click(within(roles).getByRole("button", { name: "BE 12기" }));
    const body = within(form).getByRole("textbox", { name: "본문" });
    expect(body).toHaveValue("{@역할:BE 12기}");

    await user.click(within(form).getByRole("button", { name: "채널 멘션 넣기" }));
    pop = await screen.findByRole("dialog", { name: "채널 멘션 넣기" });
    expect(await within(pop).findByRole("button", { name: "공지사항" })).toBeInTheDocument();
    await user.type(within(pop).getByLabelText("채널 이름"), "질문방{enter}");
    expect(body).toHaveValue("{@역할:BE 12기}{#채널:질문방}");
    // 바깥 템플릿 폼은 제출되지 않는다
    expect(screen.getByRole("form", { name: "템플릿 추가" })).toBeInTheDocument();
  });

  it("서버 조회 권한이 없으면 멘션은 직접 입력만", async () => {
    mockApi();
    await renderRoute(`${PATH}?cohort=${COHORT}&template=new`);
    const user = userEvent.setup();
    const form = await screen.findByRole("form", { name: "템플릿 추가" });
    await user.click(await within(form).findByRole("button", { name: "역할 멘션 넣기" }));
    const pop = await screen.findByRole("dialog", { name: "역할 멘션 넣기" });
    expect(within(pop).queryByRole("combobox", { name: "서버" })).not.toBeInTheDocument();
    await user.click(within(pop).getByRole("button", { name: "넣기" }));
    expect(within(pop).getByText("이름을 입력하세요.")).toBeInTheDocument();
    await user.type(within(pop).getByLabelText("역할 이름"), "AH 3기");
    await user.click(within(pop).getByRole("button", { name: "넣기" }));
    expect(within(form).getByRole("textbox", { name: "본문" })).toHaveValue("{@역할:AH 3기}");
  });
});
