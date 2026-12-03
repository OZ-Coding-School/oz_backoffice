import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { BotHealth, DiscordGuild } from "./api";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });

const GUILD: DiscordGuild = {
  id: "1001",
  name: "백엔드 12기 서버",
  icon_url: null,
  approximate_member_count: 1234,
  approximate_presence_count: 30,
  guild_type: "COHORT",
  cohort: { id: "c12", bootcamp_id: "b1", bootcamp_name: "백엔드", cohort_number: 12 },
};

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
  channel_checks: [{ channel_name: "봇-결과", exists: true }],
};

function access(codes: string[]): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [] })),
    cohorts: [],
  };
}

function mockApi({
  health = BROKEN,
  codes = ["discord.guild.read", "discord.guild.manage", "academy.bootcamp.read"],
}: { health?: BotHealth; codes?: string[] } = {}) {
  const calls: string[] = [];
  let current = health;
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(access(codes))),
    http.get(apiUrl("/api/v1/admin/discord/guilds/bot-invite"), () =>
      HttpResponse.json({ url: "https://discord.com/oauth2/authorize?client_id=1", permissions: ["ADMINISTRATOR"] }),
    ),
    http.get(apiUrl("/api/v1/admin/discord/guilds/{guild_id}"), ({ request }) => {
      if (new URL(request.url).searchParams.get("refresh")) calls.push("refresh");
      return HttpResponse.json(GUILD);
    }),
    http.get(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/bot-health"), () => {
      calls.push("health");
      return HttpResponse.json(current);
    }),
  );
  return { calls, fix: () => (current = HEALTHY) };
}

describe("디스코드 › 서버 상세 · 봇 점검 (FD-2a)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  it("머리에 이름·배지·서버 ID·멤버·접속, [기수 보기]는 학사 기수 패널로", async () => {
    mockApi();
    await renderRoute("/admin/discord/guilds/1001");
    expect(await screen.findByRole("heading", { name: "백엔드 12기 서버" })).toBeInTheDocument();
    expect(screen.getByText("서버 ID 1001 · 멤버 1,234명 · 접속 30명")).toBeInTheDocument();
    expect(screen.getByText("연결됨")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "기수 보기" })).toHaveAttribute(
      "href",
      "/admin/academy/bootcamps?bootcamp=b1&cohort=c12",
    );
    expect(screen.getAllByRole("link", { name: "서버" }).map((a) => a.getAttribute("href"))).toContain(
      "/admin/discord/guilds",
    );
  });

  it("문제가 있으면 탭·띠에 문제 수, 카드마다 이유와 [봇 다시 추가]", async () => {
    mockApi();
    await renderRoute("/admin/discord/guilds/1001");
    expect(await screen.findByRole("link", { name: "봇 점검 · 문제 2" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("봇 설정에 문제가 2개 있어요")).toBeInTheDocument();
    const perms = screen.getByRole("region", { name: "봇 권한" });
    expect(within(perms).getByText(/봇 역할에 관리자 권한이 없어요/)).toBeInTheDocument();
    expect(within(perms).getByRole("link", { name: "봇 다시 추가" })).toHaveAttribute(
      "href",
      "https://discord.com/oauth2/authorize?client_id=1",
    );
    const roles = screen.getByRole("region", { name: "역할 순서" });
    expect(roles).toHaveTextContent("봇의 가장 높은 역할: OZ 봇");
    expect(within(roles).getByText(/봇 역할보다 위에 있어요/)).toBeInTheDocument();
    expect(within(roles).getByText(/역할이 없어요/)).toBeInTheDocument();
    expect(
      within(screen.getByRole("region", { name: "결과 채널" })).getByText(/첫 실행 때 봇이 만들어요/),
    ).toBeInTheDocument();
  });

  it("[다시 점검]은 점검을 다시 부르고, 고쳐졌으면 정상으로 바뀐다", async () => {
    const api = mockApi();
    await renderRoute("/admin/discord/guilds/1001");
    await screen.findByText("봇 설정에 문제가 2개 있어요");
    api.fix();
    await userEvent.setup().click(screen.getByRole("button", { name: "다시 점검" }));
    expect(await screen.findByText("봇 설정이 정상이에요")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "봇 점검 정상" })).toBeInTheDocument();
  });

  it("[새로고침]은 서버 정보를 캐시 없이 읽고 점검도 다시 한다", async () => {
    const api = mockApi({ health: HEALTHY });
    await renderRoute("/admin/discord/guilds/1001");
    await screen.findByText("봇 설정이 정상이에요");
    api.calls.length = 0;
    await userEvent.setup().click(screen.getByRole("button", { name: "새로고침" }));
    await waitFor(() => expect(api.calls).toEqual(["refresh", "health"]));
    expect(await screen.findByText("Discord에서 서버 정보를 다시 읽었어요")).toBeInTheDocument();
  });

  it("조회 권한만 있으면 [봇 다시 추가]·[기수 보기]가 없다", async () => {
    mockApi({ codes: ["discord.guild.read"] });
    await renderRoute("/admin/discord/guilds/1001");
    await screen.findByText("봇 설정에 문제가 2개 있어요");
    expect(screen.queryByRole("link", { name: "봇 다시 추가" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "기수 보기" })).not.toBeInTheDocument();
  });
});
