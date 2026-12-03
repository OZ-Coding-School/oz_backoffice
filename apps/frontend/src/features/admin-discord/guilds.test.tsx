import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess, StaffCohort } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { BotHealth, DiscordGuild } from "./api";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });

function guild(id: string, name: string, extra: Partial<DiscordGuild> = {}): DiscordGuild {
  return {
    id,
    name,
    icon_url: null,
    approximate_member_count: 120,
    approximate_presence_count: 30,
    guild_type: null,
    cohort: null,
    ...extra,
  };
}

const BE12 = guild("1001", "백엔드 12기 서버", {
  guild_type: "COHORT",
  cohort: { id: "c12", bootcamp_id: "b1", bootcamp_name: "백엔드", cohort_number: 12 },
  approximate_member_count: 1234,
});
const ALUMNI = guild("1002", "OZ.NEXT", { guild_type: "ALUMNI" });
const NEW = guild("1003", "새 서버", { approximate_member_count: null, approximate_presence_count: null });

function cohort(id: string, n: number): StaffCohort {
  return {
    id,
    bootcamp_id: "b1",
    bootcamp_name: "백엔드",
    cohort_number: n,
    start_date: "2026-06-01",
    end_date: "2026-12-01",
    status: "ONGOING",
  };
}

function access(codes: string[], global = true): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({
      code,
      is_global: global,
      bootcamp_ids: global ? [] : ["b1"],
      cohort_ids: [],
    })),
    cohorts: [cohort("c12", 12), cohort("c13", 13)],
  };
}

const MANAGE = ["discord.guild.read", "discord.guild.manage"];

const BROKEN: BotHealth = {
  guild_id: "1001",
  healthy: false,
  permissions: [{ permission: "ADMINISTRATOR", granted: false }],
  bot_top_role: "OZ 봇",
  role_checks: [
    { role_name: "BE 12기", exists: true, below_bot: false },
    { role_name: "BE 12기 수료", exists: false, below_bot: null },
  ],
  channel_checks: [{ channel_name: "봇-결과", exists: false }],
};
const HEALTHY: BotHealth = {
  ...BROKEN,
  healthy: true,
  permissions: [{ permission: "ADMINISTRATOR", granted: true }],
  role_checks: [{ role_name: "BE 12기", exists: true, below_bot: true }],
  channel_checks: [],
};

function mockApi({
  codes = MANAGE,
  global = true,
  inUse = false,
  health = HEALTHY,
}: { codes?: string[]; global?: boolean; inUse?: boolean; health?: BotHealth } = {}) {
  const calls: { method: string; id: string; body?: unknown; refresh?: string | null }[] = [];
  const state = { health };
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(access(codes, global))),
    http.get(apiUrl("/api/v1/admin/discord/guilds"), ({ request }) => {
      const refresh = new URL(request.url).searchParams.get("refresh");
      if (refresh) calls.push({ method: "GET", id: "list", refresh });
      return HttpResponse.json({ items: [BE12, ALUMNI, NEW] });
    }),
    http.get(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/bot-health"), ({ params }) => {
      calls.push({ method: "HEALTH", id: String(params.guild_id) });
      return HttpResponse.json(state.health);
    }),
    http.get(apiUrl("/api/v1/admin/discord/guilds/bot-invite"), () =>
      HttpResponse.json({ url: "https://discord.com/oauth2/authorize?client_id=1", permissions: ["ADMINISTRATOR"] }),
    ),
    http.get(apiUrl("/api/v1/admin/discord/guilds/{guild_id}"), ({ params, request }) => {
      calls.push({
        method: "GET",
        id: String(params.guild_id),
        refresh: new URL(request.url).searchParams.get("refresh"),
      });
      return HttpResponse.json(BE12);
    }),
    http.post(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/connection"), async ({ params, request }) => {
      const body = (await request.json()) as { guild_type: DiscordGuild["guild_type"]; cohort_id: string | null };
      calls.push({ method: "POST", id: String(params.guild_id), body });
      return HttpResponse.json(
        {
          ...NEW,
          guild_type: body.guild_type,
          cohort: body.cohort_id
            ? { id: body.cohort_id, bootcamp_id: "b1", bootcamp_name: "백엔드", cohort_number: 13 }
            : null,
        },
        { status: 201 },
      );
    }),
    http.delete(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/connection"), ({ params }) => {
      calls.push({ method: "DELETE", id: String(params.guild_id) });
      if (inUse)
        return HttpResponse.json(
          {
            error: {
              code: "guild_in_use",
              message: "이 서버를 대상으로 하는 봇 작업이 있어 연결을 해제할 수 없습니다. 작업을 먼저 삭제하세요.",
            },
          },
          { status: 409 },
        );
      return new HttpResponse(null, { status: 204 });
    }),
  );
  // toEqual이 배열의 칸만 비교하도록 fix는 열거되지 않게 단다
  return Object.defineProperty(calls, "fix", { value: () => (state.health = HEALTHY) }) as typeof calls & {
    fix: () => void;
  };
}

/** 패널을 열면 봇 점검도 부르므로 그 호출은 빼고 본다 */
const writes = (calls: { method: string }[]) => calls.filter((c) => c.method !== "HEALTH");

describe("디스코드 › 서버 (FD-1)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  it("레일에 디스코드 모듈, 표에 서버·종류·연결 기수·멤버, 탭 건수", async () => {
    mockApi();
    await renderRoute("/admin/discord/guilds");
    expect(await screen.findByRole("heading", { name: "서버" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "디스코드" }).length).toBeGreaterThan(0);
    const table = await screen.findByRole("table", { name: "서버" });
    expect(within(table).getByRole("row", { name: "백엔드 12기 서버" })).toHaveTextContent(
      "백백엔드 12기 서버기수백엔드 12기1,23430연결됨",
    );
    expect(within(table).getByRole("row", { name: "새 서버" })).toHaveTextContent("새새 서버————미연결");
    expect(screen.getByRole("link", { name: "전체 3" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "연결됨 2" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "미연결 1" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "봇 추가" })).toHaveAttribute(
      "href",
      "https://discord.com/oauth2/authorize?client_id=1",
    );
  });

  it("탭·종류로 거른다", async () => {
    mockApi();
    await renderRoute("/admin/discord/guilds?linked=linked&type=ALUMNI");
    const table = await screen.findByRole("table", { name: "서버" });
    expect(within(table).getByRole("row", { name: "OZ.NEXT" })).toBeInTheDocument();
    expect(within(table).queryByRole("row", { name: "백엔드 12기 서버" })).not.toBeInTheDocument();
    expect(within(table).queryByRole("row", { name: "새 서버" })).not.toBeInTheDocument();
  });

  it("검색은 서버 이름·ID·연결 기수에서 찾는다", async () => {
    mockApi();
    await renderRoute("/admin/discord/guilds?q=백엔드 12기");
    const table = await screen.findByRole("table", { name: "서버" });
    expect(within(table).getAllByRole("row")).toHaveLength(2);
    expect(within(table).getByRole("row", { name: "백엔드 12기 서버" })).toBeInTheDocument();
  });

  it("[새로고침]은 캐시 없이 다시 읽는다", async () => {
    const calls = mockApi();
    await renderRoute("/admin/discord/guilds");
    await screen.findByRole("table", { name: "서버" });
    await userEvent.setup().click(screen.getByRole("button", { name: "새로고침" }));
    await waitFor(() => expect(calls).toEqual([{ method: "GET", id: "list", refresh: "true" }]));
    expect(await screen.findByText("Discord에서 서버 정보를 다시 읽었어요")).toBeInTheDocument();
  });

  it("미연결 서버를 기수 서버로 연결한다. 이미 서버가 있는 기수는 고를 수 없다", async () => {
    const calls = mockApi();
    await renderRoute("/admin/discord/guilds?guild=1003");
    const sheet = await screen.findByRole("dialog", { name: "새 서버" });
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("button", { name: "연결" }));
    const form = within(sheet).getByRole("form", { name: "서버 연결" });
    await user.click(within(form).getByRole("combobox", { name: "과정" }));
    await user.click(await screen.findByRole("option", { name: "백엔드" }));
    await user.click(within(form).getByRole("combobox", { name: "기수" }));
    expect(await screen.findByRole("option", { name: "12기 · 백엔드 12기 서버 연결됨" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    await user.click(screen.getByRole("option", { name: "13기" }));
    await user.click(within(form).getByRole("button", { name: "연결" }));
    await waitFor(() =>
      expect(writes(calls)).toEqual([{ method: "POST", id: "1003", body: { guild_type: "COHORT", cohort_id: "c13" } }]),
    );
    expect(await screen.findByText("새 서버을(를) 백엔드 13기 서버로 연결했어요")).toBeInTheDocument();
    expect(within(sheet).getByRole("region", { name: "연결" })).toHaveTextContent("연결 기수백엔드 13기");
  });

  it("수료생·취업지원 서버 연결은 기수를 보내지 않는다", async () => {
    const calls = mockApi();
    await renderRoute("/admin/discord/guilds?guild=1003");
    const sheet = await screen.findByRole("dialog", { name: "새 서버" });
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("button", { name: "연결" }));
    const form = within(sheet).getByRole("form", { name: "서버 연결" });
    await user.click(within(form).getByRole("radio", { name: "수료생·취업지원" }));
    await user.click(within(form).getByRole("button", { name: "연결" }));
    await waitFor(() =>
      expect(writes(calls)).toEqual([{ method: "POST", id: "1003", body: { guild_type: "ALUMNI", cohort_id: null } }]),
    );
  });

  it("과정 범위 권한이면 수료생·취업지원 연결 버튼이 꺼진다", async () => {
    mockApi({ global: false });
    await renderRoute("/admin/discord/guilds?guild=1003");
    const sheet = await screen.findByRole("dialog", { name: "새 서버" });
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("button", { name: "연결" }));
    const form = within(sheet).getByRole("form", { name: "서버 연결" });
    await user.click(within(form).getByRole("radio", { name: "수료생·취업지원" }));
    expect(
      within(form).getByText("수료생·취업지원 서버는 전체 범위 권한이 있어야 연결할 수 있어요."),
    ).toBeInTheDocument();
    expect(within(form).getByRole("button", { name: "연결" })).toBeDisabled();
  });

  it("연결 해제는 확인 창에서, 작업이 있으면 막힌 이유를 보여 준다", async () => {
    const calls = mockApi({ inUse: true });
    await renderRoute("/admin/discord/guilds?guild=1002");
    const sheet = await screen.findByRole("dialog", { name: "OZ.NEXT" });
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("button", { name: "연결 해제" }));
    const dialog = await screen.findByRole("dialog", { name: "연결을 해제할까요?" });
    await user.click(within(dialog).getByRole("button", { name: "연결 해제" }));
    expect(
      await within(dialog).findByText(
        "이 서버를 대상으로 하는 봇 작업이 있어 연결을 해제할 수 없습니다. 작업을 먼저 삭제하세요.",
      ),
    ).toBeInTheDocument();
    expect(writes(calls)).toEqual([{ method: "DELETE", id: "1002" }]);
  });

  it("패널은 정보 탭: 연결 기수의 [기수 보기], 아래 봇 점검 섹션에 문제와 이유", async () => {
    mockApi({ codes: [...MANAGE, "academy.bootcamp.read"], health: BROKEN });
    await renderRoute("/admin/discord/guilds?guild=1001");
    const sheet = await screen.findByRole("dialog", { name: "백엔드 12기 서버" });
    expect(within(sheet).getByRole("navigation", { name: "서버 패널" })).toHaveTextContent("정보");
    expect(within(sheet).getByRole("link", { name: "기수 보기" })).toHaveAttribute(
      "href",
      "/admin/academy/bootcamps?bootcamp=b1&cohort=c12",
    );
    const health = within(sheet).getByRole("region", { name: "봇 점검" });
    expect(await within(health).findByText("봇 설정에 문제가 2개 있어요")).toBeInTheDocument();
    const perms = within(health).getByRole("region", { name: "봇 권한" });
    expect(within(perms).getByText(/봇 역할에 관리자 권한이 없어요/)).toBeInTheDocument();
    expect(within(perms).getByRole("link", { name: "봇 다시 추가" })).toHaveAttribute(
      "href",
      "https://discord.com/oauth2/authorize?client_id=1",
    );
    const roles = within(health).getByRole("region", { name: "역할 순서" });
    expect(roles).toHaveTextContent("봇의 가장 높은 역할: OZ 봇");
    expect(within(roles).getByText(/봇 역할보다 위에 있어요/)).toBeInTheDocument();
    expect(within(roles).getByText(/역할이 없어요/)).toBeInTheDocument();
    expect(within(health).getByRole("region", { name: "결과 채널" })).toHaveTextContent("첫 실행 때 봇이 만들어요");
  });

  it("[다시 점검]은 점검을 다시 부르고 고쳐졌으면 정상, [새로고침]은 서버를 캐시 없이 읽는다", async () => {
    const calls = mockApi({ health: BROKEN });
    await renderRoute("/admin/discord/guilds?guild=1001");
    const sheet = await screen.findByRole("dialog", { name: "백엔드 12기 서버" });
    await within(sheet).findByText("봇 설정에 문제가 2개 있어요");
    calls.fix();
    const user = userEvent.setup();
    await user.click(within(sheet).getByRole("button", { name: "다시 점검" }));
    expect(await within(sheet).findByText("봇 설정이 정상이에요")).toBeInTheDocument();
    calls.length = 0;
    await user.click(within(sheet).getByRole("button", { name: "새로고침" }));
    await waitFor(() =>
      expect(calls).toEqual([
        { method: "GET", id: "1001", refresh: "true" },
        { method: "HEALTH", id: "1001" },
      ]),
    );
    // 앞 테스트의 같은 토스트가 남아 있을 수 있다
    expect((await screen.findAllByText("Discord에서 서버 정보를 다시 읽었어요")).length).toBeGreaterThan(0);
  });

  it("조회 권한만 있으면 [봇 추가]·[연결]이 없다", async () => {
    mockApi({ codes: ["discord.guild.read"] });
    await renderRoute("/admin/discord/guilds?guild=1003");
    const sheet = await screen.findByRole("dialog", { name: "새 서버" });
    expect(within(sheet).queryByRole("button", { name: "연결" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "봇 추가" })).not.toBeInTheDocument();
    expect(within(sheet).queryByRole("link", { name: "기수 보기" })).not.toBeInTheDocument();
  });
});
