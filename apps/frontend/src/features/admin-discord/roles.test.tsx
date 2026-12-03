import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { DiscordGuild, DiscordRole } from "./api";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });

const GUILD: DiscordGuild = {
  id: "1001",
  name: "백엔드 12기 서버",
  icon_url: null,
  approximate_member_count: 120,
  approximate_presence_count: 30,
  guild_type: "COHORT",
  cohort: { id: "c12", bootcamp_id: "b1", bootcamp_name: "백엔드", cohort_number: 12 },
};

function role(id: string, name: string, position: number, extra: Partial<DiscordRole> = {}): DiscordRole {
  return {
    id,
    name,
    color: null,
    hoist: false,
    mentionable: false,
    managed: false,
    is_everyone: false,
    position,
    permissions: [],
    manageable: true,
    ...extra,
  };
}

// 위부터: 봇보다 위 역할 · 봇(연동) · 다룰 수 있는 역할 셋 · @everyone
const ROLES = [
  role("4009", "서버장", 6, { manageable: false }),
  role("4008", "OZ 봇", 5, { managed: true, manageable: false }),
  role("4001", "BE 12기 운영진", 4, { color: "#e67e22", permissions: ["MANAGE_MESSAGES", "KICK_MEMBERS"] }),
  role("4002", "BE 12기", 3, { color: "#3498db", hoist: true, permissions: ["SEND_MESSAGES"] }),
  role("4003", "BE 12기 수료", 2),
  role("1001", "@everyone", 0, { is_everyone: true, manageable: false }),
];

function access(codes: string[], superAdmin = false): StaffAccess {
  return {
    is_super_admin: superAdmin,
    position: null,
    permissions: codes.map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [] })),
    cohorts: [],
  };
}

function mockApi({ codes = ["discord.guild.read", "discord.guild.manage"], superAdmin = false } = {}) {
  const calls: { method: string; id?: string; body?: unknown }[] = [];
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(access(codes, superAdmin))),
    http.get(apiUrl("/api/v1/admin/discord/guilds"), () => HttpResponse.json({ items: [GUILD] })),
    http.get(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/roles"), () => HttpResponse.json({ items: ROLES })),
    http.post(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/roles"), async ({ request }) => {
      calls.push({ method: "POST", body: await request.json() });
      return HttpResponse.json(role("4010", "새 역할", 1), { status: 201 });
    }),
    http.patch(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/roles/positions"), async ({ request }) => {
      calls.push({ method: "ORDER", body: await request.json() });
      return HttpResponse.json({ items: ROLES });
    }),
    http.patch(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/roles/{role_id}"), async ({ params, request }) => {
      calls.push({ method: "PATCH", id: String(params.role_id), body: await request.json() });
      return HttpResponse.json(ROLES[2]);
    }),
    http.delete(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/roles/{role_id}"), async ({ params, request }) => {
      calls.push({ method: "DELETE", id: String(params.role_id), body: await request.json() });
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return calls;
}

const PATH = "/admin/discord/guilds?guild=1001&tab=roles";

async function openSheet(url = PATH) {
  await renderRoute(url);
  return screen.findByRole("dialog", { name: "백엔드 12기 서버" });
}

describe("디스코드 › 서버 패널 역할 탭 (FD-2c)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  it("목록은 위치 높은 순, 잠긴 역할은 자물쇠, 고른 역할의 기본 정보와 권한 묶음", async () => {
    mockApi();
    const sheet = await openSheet(`${PATH}&role=4001`);
    const list = await within(sheet).findByRole("list", { name: "역할 목록" });
    expect(
      within(list)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual(["서버장", "OZ 봇", "BE 12기 운영진", "BE 12기", "BE 12기 수료", "@everyone"]);
    expect(within(list).getAllByRole("img", { name: "순서 고정" })).toHaveLength(3);
    expect(within(list).getAllByRole("button", { name: /순서 옮기기/ })).toHaveLength(3);

    expect(within(sheet).getByRole("heading", { name: "BE 12기 운영진" })).toBeInTheDocument();
    expect(within(sheet).getByText("#e67e22")).toBeInTheDocument();
    const perms = within(sheet).getByRole("region", { name: "권한 2개" });
    expect(perms).toHaveTextContent("멤버멤버 추방하기");
    expect(perms).toHaveTextContent("텍스트메시지 관리");
  });

  it("잠긴 역할은 이유를 보여 주고 [수정]·[삭제]가 없다", async () => {
    mockApi();
    const sheet = await openSheet(`${PATH}&role=4008`);
    expect(await within(sheet).findByText(/봇·연동이 관리하는 역할이에요/)).toBeInTheDocument();
    expect(within(sheet).queryByRole("button", { name: "수정" })).not.toBeInTheDocument();
  });

  it("↑↓로 순서를 바꾸고 [순서 저장]은 다룰 수 있는 역할의 자리만 다시 나눈다", async () => {
    const calls = mockApi();
    const sheet = await openSheet();
    const grip = await within(sheet).findByRole("button", { name: "BE 12기 수료 순서 옮기기 (위·아래 화살표)" });
    fireEvent.keyDown(grip, { key: "ArrowUp" });
    fireEvent.keyDown(grip, { key: "ArrowUp" });
    const list = within(sheet).getByRole("list", { name: "역할 목록" });
    expect(
      within(list)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual(["서버장", "OZ 봇", "BE 12기 수료바뀜", "BE 12기 운영진바뀜", "BE 12기바뀜", "@everyone"]);
    await userEvent.setup().click(within(sheet).getByRole("button", { name: "순서 저장" }));
    await waitFor(() =>
      expect(calls).toEqual([
        {
          method: "ORDER",
          body: {
            positions: [
              { role_id: "4003", position: 4 },
              { role_id: "4001", position: 3 },
              { role_id: "4002", position: 2 },
            ],
          },
        },
      ]),
    );
  });

  it("[수정]은 바꾼 칸만 보내고, 위험 권한은 최고 관리자가 아니면 꺼져 있다", async () => {
    const calls = mockApi();
    const sheet = await openSheet(`${PATH}&role=4002`);
    const user = userEvent.setup();
    await user.click(await within(sheet).findByRole("button", { name: "수정" }));
    const form = within(sheet).getByRole("form", { name: "BE 12기 수정" });
    await user.click(within(form).getByRole("switch", { name: "멘션 허용" }));
    await user.click(within(form).getByRole("button", { name: /^멤버/ }));
    expect(within(form).getByRole("checkbox", { name: "멤버 추방하기" })).toBeDisabled();
    await user.click(within(form).getByRole("checkbox", { name: "별명 변경하기" }));
    await user.click(within(form).getByRole("button", { name: "저장" }));
    await waitFor(() =>
      expect(calls).toEqual([
        {
          method: "PATCH",
          id: "4002",
          body: { mentionable: true, permissions: ["CHANGE_NICKNAME", "SEND_MESSAGES"] },
        },
      ]),
    );
  });

  it("최고 관리자는 위험 권한도 켤 수 있고, [역할 추가]로 만든다", async () => {
    const calls = mockApi({ superAdmin: true });
    const sheet = await openSheet();
    const user = userEvent.setup();
    await user.click(await within(sheet).findByRole("button", { name: "역할 추가" }));
    const form = within(sheet).getByRole("form", { name: "역할 추가" });
    await user.type(within(form).getByLabelText("이름"), "BE 12기 멘토");
    await user.click(within(form).getByRole("button", { name: /^일반/ }));
    await user.click(within(form).getByRole("checkbox", { name: "채널 관리하기" }));
    await user.click(within(form).getByRole("button", { name: "만들기" }));
    await waitFor(() =>
      expect(calls).toEqual([
        {
          method: "POST",
          body: {
            name: "BE 12기 멘토",
            color: null,
            hoist: false,
            mentionable: false,
            permissions: ["MANAGE_CHANNELS"],
          },
        },
      ]),
    );
  });

  it("삭제는 이름을 똑같이 입력해야 한다", async () => {
    const calls = mockApi();
    const sheet = await openSheet(`${PATH}&role=4003`);
    const user = userEvent.setup();
    await user.click(await within(sheet).findByRole("button", { name: "삭제" }));
    const dialog = await screen.findByRole("dialog", { name: "역할을 삭제할까요?" });
    await user.type(within(dialog).getByLabelText(/입력하세요/), "BE 12기 수료");
    await user.click(within(dialog).getByRole("button", { name: "삭제" }));
    await waitFor(() => expect(calls).toEqual([{ method: "DELETE", id: "4003", body: { confirm: "BE 12기 수료" } }]));
  });

  it("조회 권한만 있으면 [역할 추가]·손잡이·[수정]이 없다", async () => {
    mockApi({ codes: ["discord.guild.read"] });
    const sheet = await openSheet(`${PATH}&role=4002`);
    expect(await within(sheet).findByRole("heading", { name: "BE 12기" })).toBeInTheDocument();
    expect(within(sheet).queryByRole("button", { name: "역할 추가" })).not.toBeInTheDocument();
    expect(within(sheet).queryByRole("button", { name: /순서 옮기기/ })).not.toBeInTheDocument();
    expect(within(sheet).queryByRole("button", { name: "수정" })).not.toBeInTheDocument();
  });
});
