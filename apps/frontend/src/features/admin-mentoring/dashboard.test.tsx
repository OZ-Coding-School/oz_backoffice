import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import { monthGrid, nextDay, type Dashboard } from "./dashboard-api";
import type { AdminRequest, AdminSession } from "./team-activity-api";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const NOW = new Date("2026-11-20T03:00:00Z"); // 11/20(금) 12:00 KST

function access(codes = ["mentoring.dashboard.read", "mentoring.request.read"]): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [] })),
    cohorts: [
      {
        id: "c12",
        bootcamp_id: "b1",
        bootcamp_name: "백엔드 부트캠프",
        cohort_number: 12,
        start_date: "2026-09-01",
        end_date: "2027-02-28",
        status: "ONGOING",
      },
    ],
  };
}

const counts = (scheduled: number, completed: number, no_show: number, canceled: number) => ({
  scheduled,
  completed,
  no_show,
  canceled,
  total: scheduled + completed + no_show,
});
const balance = (count: number, total: number, held: number, used: number) => ({
  account_count: count,
  total_minutes: total,
  held_minutes: held,
  used_minutes: used,
  remaining_minutes: total - held - used,
});

const DASHBOARD: Dashboard = {
  month: "2026-11",
  summary: { ...counts(2, 7, 2, 1), completion_rate: 64, pending_requests: 3, unrecorded: 2 },
  mentors: [
    {
      mentor_id: "m1",
      mentor_name: "김멘토",
      mentor_display_name: "멘토K",
      month: counts(1, 5, 1, 0),
      cohort_total: 12,
    },
    {
      mentor_id: "m2",
      mentor_name: "이멘토",
      mentor_display_name: "이멘토",
      month: counts(1, 2, 1, 1),
      cohort_total: 8,
    },
  ],
  days: [
    { date: "2026-11-03", ...counts(0, 2, 0, 0) },
    { date: "2026-11-20", ...counts(1, 0, 0, 1) },
  ],
  one_on_one: balance(10, 2400, 120, 600),
  team: balance(3, 1440, 60, 300),
  todos: {
    unrecorded: {
      total: 2,
      items: [
        { session_id: "se9", request_id: "r9", mentor_id: "m1", title: "ERD 리뷰", starts_at: "2026-11-18T05:00:00Z" },
      ],
    },
    low_balance: { total: 1, items: [{ kind: "STUDENT", owner_id: "s1", name: "가수강", remaining_minutes: 30 }] },
    ungranted: { total: 7, items: [{ kind: "TEAM", owner_id: "t2", name: "베타", remaining_minutes: null }] },
    unassigned: { total: 0, items: [] },
    recording_failed: {
      total: 1,
      items: [
        { session_id: "se5", request_id: "r5", mentor_id: "m2", title: "API 설계", starts_at: "2026-11-10T05:00:00Z" },
      ],
    },
  },
};

const session = (overrides: Partial<AdminSession>): AdminSession =>
  ({
    id: "se1",
    status: "SCHEDULED",
    title: "제목",
    topic: "포트폴리오 리뷰",
    starts_at: "2026-11-20T05:00:00Z",
    ends_at: "2026-11-20T06:00:00Z",
    request_id: "r1",
    team_id: null,
    team_label: null,
    requester_name: "가수강",
    mentor_display_name: "멘토K",
    ...overrides,
  }) as AdminSession;

function mockApi(opts: { access?: StaffAccess } = {}) {
  const calls: string[] = [];
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(opts.access ?? access())),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/dashboard"), ({ request }) => {
      calls.push(`dashboard${new URL(request.url).search}`);
      return HttpResponse.json(DASHBOARD);
    }),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/sessions"), ({ request }) => {
      const url = new URL(request.url);
      calls.push(`sessions${url.search}`);
      const day = url.searchParams.get("from")?.slice(0, 10);
      const items =
        day === "2026-11-20"
          ? [
              session({
                id: "se2",
                starts_at: "2026-11-20T08:00:00Z",
                ends_at: "2026-11-20T09:00:00Z",
                status: "CANCELED",
                topic: "진로 상담",
              }),
              session({}),
            ]
          : [];
      return HttpResponse.json({ items, total: items.length, limit: 100, offset: 0 });
    }),
  );
  return calls;
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  resetAuth();
  mockSignedIn(ADMIN);
});
afterEach(() => vi.useRealTimers());

describe("달력 계산", () => {
  it("다음 날·달력 칸", () => {
    expect(nextDay("2026-11-30")).toBe("2026-12-01");
    expect(nextDay("2026-12-31")).toBe("2027-01-01");
    const grid = monthGrid("2026-11"); // 11/1은 일요일
    expect(grid[0]).toBe("2026-11-01");
    expect(grid.length % 7).toBe(0);
    expect(grid.filter(Boolean)).toHaveLength(30);
    expect(monthGrid("2026-12").slice(0, 3)).toEqual([null, null, "2026-12-01"]); // 12/1은 화요일
  });
});

describe("멘토링 > 대시보드 (FE-23·F107)", () => {
  it("메뉴는 현재 기수로, 이번 달·오늘: 요약·오늘 일정(이른 순)·할 일·멘토별·계좌", async () => {
    const calls = mockApi();
    const { router } = await renderRoute("/admin/mentoring/dashboard");
    // 메뉴 주소에 기수가 없으면 현재 기수를 붙인다 (F108)
    await waitFor(() => expect(router.state.location.search).toMatchObject({ cohort: "c12" }));
    expect(router.state.location.pathname).toBe("/admin/mentoring/dashboard");
    expect(await screen.findByRole("heading", { level: 2, name: "2026년 11월" })).toBeInTheDocument();
    expect(calls[0]).toBe("dashboard?month=2026-11");
    expect(screen.getByText("64%")).toBeInTheDocument();
    expect(screen.getByText("예정 2 · 완료 7 · 노쇼 2 · 취소 1")).toBeInTheDocument();

    const today = screen.getByRole("region", { name: "11/20(금) 일정" });
    const cards = await within(today).findAllByRole("link");
    expect(cards.map((c) => c.textContent)).toEqual([
      expect.stringContaining("14:00 ~ 15:00예정포트폴리오 리뷰"),
      expect.stringContaining("17:00 ~ 18:00취소진로 상담"),
    ]);
    // 예약 패널은 대시보드에서 제자리로 연다 (F110)
    expect(cards[0]).toHaveAttribute("href", "/admin/mentoring/dashboard?cohort=c12&request=r1");

    const todo = screen.getByRole("region", { name: "기록 미제출 세션" });
    expect(within(todo).getByText("2건")).toBeInTheDocument();
    expect(within(todo).getByRole("link", { name: /ERD 리뷰/ })).toHaveAttribute(
      "href",
      "/admin/mentoring/dashboard?cohort=c12&request=r9",
    );
    expect(
      within(screen.getByRole("region", { name: "남은 시간 부족" })).getByRole("link", { name: /가수강/ }),
    ).toHaveAttribute("href", "/admin/mentoring/one-on-one/s1?cohort=c12");
    expect(
      within(screen.getByRole("region", { name: "시간 미지급" })).getByRole("link", { name: /팀 베타/ }),
    ).toHaveAttribute("href", "/admin/mentoring/teams/t2?cohort=c12");
    expect(
      within(screen.getByRole("region", { name: "시간 미지급" })).getByRole("link", { name: "1:1 멘토링" }),
    ).toBeInTheDocument();
    expect(screen.getByText("모든 수강생이 팀에 있어요")).toBeInTheDocument();

    // 예정 1 · 완료 5 · 노쇼 1 · 취소 0 · 이달 7 · 누적 12
    expect(screen.getByRole("row", { name: "멘토K (김멘토)" })).toHaveTextContent("멘토K (김멘토)1510712");
    expect(screen.getByRole("group", { name: "1:1 계좌" })).toHaveTextContent("30%");
  });

  it("날짜를 누르면 그날 일정, 멘토를 고르면 달력·그날 일정을 그 멘토로", async () => {
    const calls = mockApi();
    const { router } = await renderRoute("/admin/mentoring/dashboard?cohort=c12");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("gridcell", { name: /11\/3\(화\) 세션 2건/ }));
    await waitFor(() => expect(router.state.location.search).toMatchObject({ date: "2026-11-03" }));
    expect(await screen.findByText("이날 일정이 없어요.")).toBeInTheDocument();
    expect(calls).toContain(
      "sessions?from=2026-11-03T00%3A00%3A00%2B09%3A00&to=2026-11-04T00%3A00%3A00%2B09%3A00&limit=100",
    );

    await user.click(screen.getByRole("combobox", { name: "멘토" }));
    await user.click(await screen.findByRole("option", { name: "이멘토" }));
    await waitFor(() => expect(calls).toContain("dashboard?month=2026-11&mentor_id=m2"));
    await waitFor(() => expect(calls.at(-1)).toContain("mentor_id=m2"));
  });

  it("달을 옮기면 그 달 1일을 고른다", async () => {
    const calls = mockApi();
    const { router } = await renderRoute("/admin/mentoring/dashboard?cohort=c12&date=2026-11-03");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "다음 달" }));
    await waitFor(() => expect(router.state.location.search).toEqual({ cohort: "c12", month: "2026-12" }));
    await waitFor(() => expect(calls).toContain("dashboard?month=2026-12"));
    expect(await screen.findByRole("region", { name: "12/1(화) 일정" })).toBeInTheDocument();
  });

  it("일정 카드를 누르면 대시보드에서 예약 패널이 열리고 닫으면 그대로다 (F110)", async () => {
    mockApi({ access: access(["mentoring.dashboard.read", "mentoring.request.read"]) });
    const reservation: AdminRequest = {
      id: "r1",
      status: "PENDING",
      team_id: null,
      team_label: null,
      requester_id: "s1",
      requester_name: "가수강",
      mentor_id: "m1",
      mentor_display_name: "멘토K",
      mentor_headline: null,
      topic: "포트폴리오 리뷰",
      detail: "봐 주세요",
      desired_times: ["2026-11-20T05:00:00Z"],
      duration: 60,
      reject_reason: null,
      rejected_at: null,
      cancel_reason: null,
      canceled_at: null,
      canceled_by: null,
      session: null,
      balance: { state: "HELD", minutes: 60 },
      replaced_request_id: null,
      created_at: "2026-11-18T01:00:00Z",
      cohort_id: "c12",
      bootcamp_name: "백엔드 부트캠프",
      cohort_number: 12,
      requester_status: "ENROLLED",
      mentor_name: "김멘토",
    };
    const asked: string[] = [];
    server.use(
      http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/requests/{request_id}"), ({ params }) => {
        asked.push(String(params.request_id));
        return HttpResponse.json(reservation);
      }),
    );
    const { router } = await renderRoute("/admin/mentoring/dashboard?cohort=c12");
    const today = await screen.findByRole("region", { name: "11/20(금) 일정" });
    const user = userEvent.setup();
    await user.click((await within(today).findAllByRole("link"))[0]!);
    const sheet = await screen.findByRole("dialog", { name: "포트폴리오 리뷰" });
    expect(router.state.location.pathname).toBe("/admin/mentoring/dashboard");
    expect(asked).toEqual(["r1"]);
    expect(within(sheet).getByRole("link", { name: "전체 화면에서 보기" })).toHaveAttribute(
      "href",
      "/admin/mentoring/reservations?cohort=c12&request=r1",
    );
    await user.click(within(sheet).getByRole("button", { name: "닫기" }));
    await waitFor(() => expect(router.state.location.search).toEqual({ cohort: "c12" }));
    expect(screen.getByRole("region", { name: "11/20(금) 일정" })).toBeInTheDocument();
  });

  it("대시보드 권한이 없으면 메뉴에 없다", async () => {
    mockApi({ access: access(["mentoring.request.read"]) });
    server.use(
      http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/requests"), () =>
        HttpResponse.json({
          items: [],
          total: 0,
          limit: 20,
          offset: 0,
          counts: { PENDING: 0, APPROVED: 0, REJECTED: 0, CANCELED: 0, unrecorded: 0 },
        }),
      ),
    );
    await renderRoute("/admin/mentoring/reservations?cohort=c12");
    const menu = await screen.findByRole("navigation", { name: "메뉴" });
    expect(within(menu).queryByRole("link", { name: "대시보드" })).not.toBeInTheDocument();
  });
});
