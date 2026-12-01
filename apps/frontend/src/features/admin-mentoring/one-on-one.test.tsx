import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { MentoringSettings } from "./api";
import type { Mentee } from "./mentees-api";
import type { AdminRequest, AdminThread } from "./team-activity-api";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const SETTINGS: MentoringSettings = {
  cohort_id: "c12",
  allow_1_on_1: true,
  allow_team_mentoring: true,
  allowed_duration: 60,
  max_pending_requests: 3,
  min_lead_hours: 24,
  weekday_hours: { start: "10:00", end: "22:00" },
  weekend_hours: null,
  updated_at: "2026-11-02T05:10:00Z",
};
const ACCOUNT = {
  id: "a1",
  valid_from: "2026-09-01",
  valid_until: "2027-02-28",
  is_expired: false,
  total_minutes: 240,
  held_minutes: 60,
  used_minutes: 60,
  remaining_minutes: 120,
};
const mentee = (overrides: Partial<Mentee> = {}): Mentee => ({
  student_id: "s1",
  name: "가수강",
  is_signed_up: true,
  status: "ENROLLED",
  team: { id: "t1", label: "알파" },
  account: ACCOUNT,
  pending_request_count: 1,
  upcoming_session_count: 2,
  completed_session_count: 3,
  ...overrides,
});
const NA = mentee({ student_id: "s2", name: "나수강", is_signed_up: false, team: null, account: null });

function access(codes = ["mentoring.request.read", "mentoring.balance.manage", "mentoring.chat.read"]): StaffAccess {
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

const thread = (id: string, mentor: string): AdminThread => ({
  id,
  kind: "DIRECT",
  cohort_id: "c12",
  student_id: "s1",
  student_name: "가수강",
  team_id: null,
  team_label: null,
  mentor_id: `m-${id}`,
  mentor_display_name: mentor,
  last_message_at: null,
  last_message: null,
  unread_count: 0,
  mentor_name: mentor,
});

function mockApi(opts: { access?: StaffAccess; detail?: Mentee | null } = {}) {
  const calls: { path: string; body?: unknown; query?: string }[] = [];
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(opts.access ?? access())),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-settings"), () => HttpResponse.json(SETTINGS)),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/mentees"), ({ request }) => {
      const url = new URL(request.url);
      calls.push({ path: "list", query: url.search });
      const q = url.searchParams.get("q") ?? "";
      const items = [mentee(), NA].filter((m) => m.name.includes(q));
      return HttpResponse.json({ items, total: items.length, limit: 50, offset: 0 });
    }),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/mentees/{student_id}"), () =>
      opts.detail === null
        ? HttpResponse.json({ error: { code: "student_not_found", message: "x" } }, { status: 404 })
        : HttpResponse.json(opts.detail ?? mentee()),
    ),
    http.post(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-balances/grants"), async ({ request }) => {
      calls.push({ path: "grant", body: await request.json() });
      return HttpResponse.json({
        granted: [{ owner_id: "s2", account_id: "a2", minutes: 240, created: true }],
        skipped: [],
      });
    }),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-balances/{account_id}/transactions"), () =>
      HttpResponse.json([]),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/requests"), ({ request }) => {
      calls.push({ path: "requests", query: new URL(request.url).search });
      return HttpResponse.json({
        items: [] as AdminRequest[],
        total: 0,
        limit: 20,
        offset: 0,
        counts: { PENDING: 0, APPROVED: 0, REJECTED: 0, CANCELED: 0, unrecorded: 0 },
      });
    }),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/chat/threads"), ({ request }) => {
      calls.push({ path: "threads", query: new URL(request.url).search });
      return HttpResponse.json({
        items: [thread("th1", "멘토K"), thread("th2", "이멘토")],
        total: 2,
        limit: 20,
        offset: 0,
      });
    }),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/chat/threads/{thread_id}/messages"), ({ params }) =>
      HttpResponse.json({
        items: [
          {
            id: `msg-${String(params.thread_id)}`,
            thread_id: String(params.thread_id),
            sender_kind: "STUDENT",
            sender_id: "u1",
            sender_name: "가수강",
            body: `${String(params.thread_id)} 메시지`,
            is_deleted: false,
            created_at: "2026-11-15T00:25:00Z",
          },
        ],
        next_before: null,
      }),
    ),
  );
  return calls;
}

beforeEach(() => {
  resetAuth();
  mockSignedIn(ADMIN);
});

describe("멘토링 > 1:1 멘토링 (FE-20·F101)", () => {
  it("메뉴는 현재 기수로 보내고, 수강 중 수강생의 1:1 잔여·대기 예약·세션 수를 보여 준다", async () => {
    const calls = mockApi();
    const { router } = await renderRoute("/admin/mentoring/one-on-one");
    await waitFor(() => expect(router.state.location.pathname).toBe("/admin/mentoring/one-on-one"));
    expect(await screen.findByRole("heading", { level: 1, name: "1:1 멘토링" })).toBeInTheDocument();
    const ga = await screen.findByRole("row", { name: "가수강" });
    expect(within(ga).getByText("2시간")).toBeInTheDocument();
    expect(within(ga).getByText("알파")).toBeInTheDocument();
    expect(within(ga).getByText("2 · 3")).toBeInTheDocument();
    expect(within(screen.getByRole("row", { name: "나수강" })).getByText("지급 전")).toBeInTheDocument();
    expect(calls.find((c) => c.path === "list")?.query).toContain("status=ENROLLED");
  });

  it("고른 수강생에게 1:1 시간을 지급한다", async () => {
    const calls = mockApi();
    await renderRoute("/admin/mentoring/one-on-one?cohort=c12");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("checkbox", { name: "나수강 고르기" }));
    expect(screen.getByText("1명 선택")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "시간 지급" }));
    const panel = await screen.findByRole("dialog", { name: "1:1 시간 지급" });
    await user.type(within(panel).getByLabelText("사유"), "기본 지급");
    await user.click(within(panel).getByRole("button", { name: "지급" }));
    // 시간은 운영진이 항상 정한다 (A130)
    expect(await within(panel).findByText("지급 시간을 1시간 이상의 시간(정수)으로 적어 주세요.")).toBeInTheDocument();
    await user.type(within(panel).getByLabelText("시간"), "4");
    await user.click(within(panel).getByRole("button", { name: "지급" }));
    await waitFor(() =>
      expect(calls.find((c) => c.path === "grant")?.body).toMatchObject({
        target: "STUDENTS",
        ids: ["s2"],
        minutes: 240,
        reason: "기본 지급",
      }),
    );
    expect(await screen.findByText("1명에게 시간을 지급했어요")).toBeInTheDocument();
  });

  it("행을 누르면 상세: 머리·요약, 시간 계좌 탭이 먼저, 예약 탭은 그 수강생의 1:1 예약만", async () => {
    const calls = mockApi();
    const { router } = await renderRoute("/admin/mentoring/one-on-one?cohort=c12");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("link", { name: "가수강" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/admin/mentoring/one-on-one/s1"));
    expect(await screen.findByRole("heading", { level: 1, name: "가수강" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "알파" })).toHaveAttribute("href", "/admin/mentoring/teams/t1?cohort=c12");
    expect(await screen.findByRole("region", { name: "1:1 계좌" })).toBeInTheDocument();
    const tabs = screen.getByRole("navigation", { name: "1:1 멘토링 상세" });
    await user.click(within(tabs).getByRole("link", { name: "예약" }));
    expect(await screen.findByText("아직 1:1 예약이 없어요")).toBeInTheDocument();
    expect(calls.find((c) => c.path === "requests")?.query).toContain("student_id=s1");
  });

  it("채팅 탭: 대화 중인 멘토 방 목록과 고른 방을 나란히 보여 준다", async () => {
    mockApi();
    await renderRoute("/admin/mentoring/one-on-one/s1?cohort=c12&tab=chat");
    const chat = await screen.findByRole("region", { name: "1:1 채팅" });
    expect(await within(chat).findByText("th1 메시지")).toBeInTheDocument();
    const rooms = within(chat).getByRole("navigation", { name: "대화 목록" });
    expect(within(rooms).getAllByRole("button")).toHaveLength(2);
    const user = userEvent.setup();
    await user.click(within(rooms).getByRole("button", { name: /멘토 이멘토/ }));
    expect(await within(chat).findByText("th2 메시지")).toBeInTheDocument();
  });

  it("계좌가 없으면 [시간 지급], 조회 권한만 있으면 지급·체크가 없다", async () => {
    mockApi({ detail: NA, access: access(["mentoring.request.read"]) });
    await renderRoute("/admin/mentoring/one-on-one/s2?cohort=c12");
    expect(await screen.findByText("아직 1:1 시간을 지급하지 않았어요")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "시간 지급" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "채팅" })).not.toBeInTheDocument();
  });

  it("다른 기수의 수강생이면 찾을 수 없다고 알려 준다", async () => {
    mockApi({ detail: null });
    await renderRoute("/admin/mentoring/one-on-one/s9?cohort=c12");
    expect(await screen.findByText("수강생을 찾을 수 없어요")).toBeInTheDocument();
  });
});
