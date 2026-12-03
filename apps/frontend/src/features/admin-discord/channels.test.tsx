import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { ChannelTree, DiscordChannel, DiscordGuild, DiscordRole } from "./api";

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

function channel(id: string, name: string, extra: Partial<DiscordChannel> = {}): DiscordChannel {
  return {
    id,
    type: "TEXT",
    name,
    position: 0,
    parent_id: null,
    topic: null,
    role_overwrites: [],
    has_other_overwrites: false,
    ...extra,
  };
}

const TREE: ChannelTree = {
  uncategorized: [channel("2001", "환영")],
  categories: [
    {
      ...channel("3001", "안내", { type: "CATEGORY" }),
      channels: [
        channel("2002", "공지", {
          parent_id: "3001",
          topic: "운영진 공지",
          role_overwrites: [
            { role_id: "1001", view_channel: "inherit", send_messages: "deny" },
            { role_id: "4001", view_channel: "allow", send_messages: "allow" },
          ],
          has_other_overwrites: true,
        }),
        channel("2003", "라운지", { type: "VOICE", parent_id: "3001" }),
      ],
    },
  ],
};

function role(id: string, name: string, extra: Partial<DiscordRole> = {}): DiscordRole {
  return {
    id,
    name,
    color: null,
    hoist: false,
    mentionable: false,
    managed: false,
    is_everyone: false,
    position: 1,
    permissions: [],
    manageable: true,
    ...extra,
  };
}

const ROLES = [
  role("4001", "BE 12기", { color: "#3366ff", position: 3 }),
  role("4002", "BE 12기 수료", { position: 2 }),
  role("1001", "@everyone", { is_everyone: true, position: 0 }),
];

function access(codes: string[]): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [] })),
    cohorts: [],
  };
}

function mockApi(codes = ["discord.guild.read", "discord.guild.manage"]) {
  const calls: { method: string; id?: string; body?: unknown }[] = [];
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(access(codes))),
    http.get(apiUrl("/api/v1/admin/discord/guilds"), () => HttpResponse.json({ items: [GUILD] })),
    http.get(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/channels"), () => HttpResponse.json(TREE)),
    http.get(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/roles"), () => HttpResponse.json({ items: ROLES })),
    http.post(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/channels"), async ({ request }) => {
      const body = await request.json();
      calls.push({ method: "POST", body });
      return HttpResponse.json(channel("2009", "새 채널"), { status: 201 });
    }),
    http.patch(apiUrl("/api/v1/admin/discord/guilds/{guild_id}/channels/{channel_id}"), async ({ params, request }) => {
      const body = await request.json();
      calls.push({ method: "PATCH", id: String(params.channel_id), body });
      return HttpResponse.json(channel(String(params.channel_id), "공지"));
    }),
    http.delete(
      apiUrl("/api/v1/admin/discord/guilds/{guild_id}/channels/{channel_id}"),
      async ({ params, request }) => {
        const body = await request.json();
        calls.push({ method: "DELETE", id: String(params.channel_id), body });
        return new HttpResponse(null, { status: 204 });
      },
    ),
  );
  return calls;
}

const PATH = "/admin/discord/guilds?guild=1001&tab=channels";

async function openSheet(url = PATH) {
  await renderRoute(url);
  return screen.findByRole("dialog", { name: "백엔드 12기 서버" });
}

describe("디스코드 › 서버 패널 채널 탭 (FD-2b)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(ADMIN);
  });

  it("트리는 카테고리 밖 채널 → 카테고리 > 채널, 고른 채널의 기본 정보와 역할별 권한", async () => {
    mockApi();
    const sheet = await openSheet(`${PATH}&channel=2002`);
    const tree = await within(sheet).findByRole("navigation", { name: "채널 목록" });
    const items = within(tree)
      .getAllByRole("button")
      .map((b) => b.getAttribute("aria-label") ?? b.textContent);
    expect(items).toEqual(["환영", "안내 접기", "안내", "공지", "라운지"]);
    expect(within(tree).getByRole("button", { name: "공지" })).toHaveAttribute("aria-current", "true");

    expect(within(sheet).getByRole("heading", { name: "공지" })).toBeInTheDocument();
    expect(within(sheet).getByText("운영진 공지")).toBeInTheDocument();
    const table = await within(sheet).findByRole("table", { name: "역할별 권한" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((r) => r.textContent)).toEqual(["@everyone상속거부", "BE 12기허용허용"]);
    expect(within(sheet).getByText(/멤버별 설정이나 보기·보내기 외의 권한 설정도 있어요/)).toBeInTheDocument();

    // 카테고리를 접으면 안의 채널이 숨는다
    await userEvent.setup().click(within(tree).getByRole("button", { name: "안내 접기" }));
    expect(within(tree).queryByRole("button", { name: "공지" })).not.toBeInTheDocument();
  });

  it("[수정]은 같은 자리에서, 바꾼 칸만 보낸다", async () => {
    const calls = mockApi();
    const sheet = await openSheet(`${PATH}&channel=2002`);
    const user = userEvent.setup();
    await user.click(await within(sheet).findByRole("button", { name: "수정" }));
    const form = within(sheet).getByRole("form", { name: "공지 수정" });
    const name = within(form).getByLabelText("이름");
    await user.clear(name);
    await user.type(name, "공지사항");
    const view = within(form).getByRole("radiogroup", { name: "@everyone 채널 보기" });
    await user.click(within(view).getByRole("radio", { name: "거부" }));
    await user.click(within(form).getByRole("button", { name: "BE 12기 빼기" }));
    await user.click(within(form).getByRole("button", { name: "저장" }));
    await waitFor(() =>
      expect(calls).toEqual([
        {
          method: "PATCH",
          id: "2002",
          body: {
            name: "공지사항",
            role_overwrites: [{ role_id: "1001", view_channel: "deny", send_messages: "deny" }],
          },
        },
      ]),
    );
    expect(await within(sheet).findByRole("button", { name: "수정" })).toBeInTheDocument();
  });

  it("[채널 추가]로 카테고리를 만들면 그 카테고리를 고른다", async () => {
    const calls = mockApi();
    const sheet = await openSheet();
    const user = userEvent.setup();
    await user.click(await within(sheet).findByRole("button", { name: "채널 추가" }));
    const form = within(sheet).getByRole("form", { name: "채널 추가" });
    await user.click(within(form).getByRole("radio", { name: "카테고리" }));
    expect(within(form).queryByLabelText("카테고리")).not.toBeInTheDocument();
    expect(within(form).queryByLabelText("토픽")).not.toBeInTheDocument();
    await user.type(within(form).getByLabelText("이름"), "프로젝트");
    await user.click(within(form).getByRole("combobox", { name: "역할 추가" }));
    await user.click(await screen.findByRole("option", { name: "BE 12기 수료" }));
    await user.click(within(form).getByRole("button", { name: "만들기" }));
    await waitFor(() =>
      expect(calls).toEqual([
        {
          method: "POST",
          body: {
            type: "CATEGORY",
            name: "프로젝트",
            parent_id: null,
            topic: null,
            role_overwrites: [{ role_id: "4002", view_channel: "inherit", send_messages: "inherit" }],
          },
        },
      ]),
    );
  });

  it("삭제는 이름을 똑같이 입력해야 버튼이 켜진다", async () => {
    const calls = mockApi();
    const sheet = await openSheet(`${PATH}&channel=2001`);
    const user = userEvent.setup();
    await user.click(await within(sheet).findByRole("button", { name: "삭제" }));
    const dialog = await screen.findByRole("dialog", { name: "채널을 삭제할까요?" });
    const confirm = within(dialog).getByLabelText(/입력하세요/);
    const button = within(dialog).getByRole("button", { name: "삭제" });
    await user.type(confirm, "환");
    expect(button).toBeDisabled();
    await user.type(confirm, "영");
    await user.click(button);
    await waitFor(() => expect(calls).toEqual([{ method: "DELETE", id: "2001", body: { confirm: "환영" } }]));
    expect(await within(sheet).findByText(/왼쪽에서 채널이나 카테고리를 고르면/)).toBeInTheDocument();
  });

  it("조회 권한만 있으면 [채널 추가]·[수정]·[삭제]가 없다", async () => {
    mockApi(["discord.guild.read"]);
    const sheet = await openSheet(`${PATH}&channel=2002`);
    expect(await within(sheet).findByRole("heading", { name: "공지" })).toBeInTheDocument();
    expect(within(sheet).queryByRole("button", { name: "채널 추가" })).not.toBeInTheDocument();
    expect(within(sheet).queryByRole("button", { name: "수정" })).not.toBeInTheDocument();
    expect(within(sheet).queryByRole("button", { name: "삭제" })).not.toBeInTheDocument();
  });
});
