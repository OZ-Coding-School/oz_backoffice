import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess, StaffCohort } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { MentoringSettings } from "./api";
import type { TeamTransaction } from "./team-detail-api";
import type { AdminTeam, CohortAssignment } from "./teams-api";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const COHORT: StaffCohort = {
  id: "c12",
  bootcamp_id: "b1",
  bootcamp_name: "백엔드 부트캠프",
  cohort_number: 12,
  start_date: "2026-09-01",
  end_date: "2027-02-28",
  status: "ONGOING",
};
const SETTINGS: MentoringSettings = {
  cohort_id: "c12",
  allow_1_on_1: true,
  allow_team_mentoring: true,
  allowed_duration: 60,
  default_1on1_minutes: 240,
  default_team_minutes: 360,
  max_pending_requests: 3,
  min_lead_hours: 24,
  weekday_hours: { start: "10:00", end: "22:00" },
  weekend_hours: null,
  updated_at: "2026-11-02T05:10:00Z",
};
const member = (id: string, name: string) => ({
  student_id: id,
  name,
  is_signed_up: true,
  status: "ENROLLED" as const,
});
const ACCOUNT = {
  id: "a1",
  valid_from: "2026-09-01",
  valid_until: "2027-02-28",
  is_expired: false,
  total_minutes: 360,
  held_minutes: 60,
  used_minutes: 120,
  remaining_minutes: 180,
};
const TEAM: AdminTeam = {
  id: "t1",
  cohort_id: "c12",
  team_number: 1,
  name: "알파",
  label: "알파",
  mentor: { mentor_id: "m1", name: "김멘토", display_name: "멘토K" },
  members: [member("s1", "가수강"), { ...member("s2", "나수강"), is_signed_up: false }],
  account: ACCOUNT,
  pending_request_count: 1,
  upcoming_session_count: 2,
  completed_session_count: 3,
};
const assignment = (mentorId: string, name: string, display: string): CohortAssignment => ({
  id: `as-${mentorId}`,
  cohort_id: "c12",
  mentor_id: mentorId,
  mentor_name: name,
  mentor_display_name: display,
  start_date: "2026-09-01",
  end_date: null,
  is_active: true,
  deactivated_at: null,
  deactivation_reason: null,
  contract_id: "k1",
  contract: null,
  created_at: "2026-09-01T00:00:00Z",
  updated_at: "2026-09-01T00:00:00Z",
});
const LEDGER: TeamTransaction[] = [
  {
    id: "x2",
    type: "HOLD",
    amount: 60,
    after_remaining: 180,
    after_held: 60,
    reason: "팀 멘토링 신청",
    created_at: "2026-11-20T03:00:00Z",
  },
  {
    id: "x1",
    type: "STAFF_GRANT",
    amount: 360,
    after_remaining: 360,
    after_held: 0,
    reason: "팀 기본 지급",
    created_at: "2026-11-01T01:00:00Z",
  },
];

function access(codes = ["mentoring.team.read", "mentoring.team.manage", "mentoring.balance.manage"]): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [] })),
    cohorts: [COHORT],
  };
}

type Call = { path: string; body?: unknown; key?: string | null };

function mockApi(opts: { access?: StaffAccess; team?: AdminTeam | null; deleteError?: string } = {}) {
  const calls: Call[] = [];
  const team = opts.team === undefined ? TEAM : opts.team;
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(opts.access ?? access())),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-settings"), () => HttpResponse.json(SETTINGS)),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-teams"), () => HttpResponse.json(team ? [team] : [])),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-teams/unassigned-students"), () =>
      HttpResponse.json([member("s4", "라수강"), member("s5", "마수강")]),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-teams/{team_id}"), () =>
      team
        ? HttpResponse.json(team)
        : HttpResponse.json({ error: { code: "team_not_found", message: "팀을 찾을 수 없습니다." } }, { status: 404 }),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentor-assignments"), () =>
      HttpResponse.json([assignment("m1", "김멘토", "멘토K"), assignment("m2", "이멘토", "이멘토")]),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-balances/{account_id}/transactions"), () =>
      HttpResponse.json(LEDGER),
    ),
    http.patch(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-teams/{team_id}"), async ({ request }) => {
      const body = await request.json();
      calls.push({ path: "update", body });
      return HttpResponse.json({ ...TEAM, canceled_pending_requests: 1 });
    }),
    http.delete(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-teams/{team_id}"), () => {
      calls.push({ path: "delete" });
      return opts.deleteError
        ? HttpResponse.json({ error: { code: opts.deleteError, message: "x" } }, { status: 409 })
        : new HttpResponse(null, { status: 204 });
    }),
    http.post(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-teams/{team_id}/members"), async ({ request }) => {
      const body = await request.json();
      calls.push({ path: "add", body });
      return HttpResponse.json(TEAM);
    }),
    http.delete(
      apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-teams/{team_id}/members/{student_id}"),
      ({ params }) => {
        calls.push({ path: `remove:${String(params.student_id)}` });
        return HttpResponse.json({ ...TEAM, canceled_pending_requests: 0 });
      },
    ),
    http.post(
      apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-balances/{account_id}/adjustments"),
      async ({ request }) => {
        const body = await request.json();
        calls.push({ path: "adjust", body, key: request.headers.get("Idempotency-Key") });
        return HttpResponse.json({
          ...ACCOUNT,
          owner_type: "TEAM",
          owner_id: "t1",
          owner_name: "알파",
        });
      },
    ),
    http.patch(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-balances/{account_id}"), async ({ request }) => {
      const body = await request.json();
      calls.push({ path: "validity", body });
      return HttpResponse.json({ ...ACCOUNT, owner_type: "TEAM", owner_id: "t1", owner_name: "알파" });
    }),
  );
  return calls;
}

beforeEach(() => {
  resetAuth();
  mockSignedIn(ADMIN);
});

describe("멘토링 > 팀 상세 (FE-19c-1)", () => {
  it("팀 멘토링 표의 행을 누르면 팀 상세: 머리·요약과 팀원 탭", async () => {
    mockApi();
    const { router } = await renderRoute("/admin/cohorts/c12/mentoring/teams");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("link", { name: "알파" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/admin/cohorts/c12/mentoring/teams/t1"));
    expect(await screen.findByRole("heading", { level: 1, name: "알파" })).toBeInTheDocument();
    expect(screen.getByText("백엔드 부트캠프 12기 · 담당 멘토 멘토K (김멘토)")).toBeInTheDocument();
    expect(screen.getByText("3시간")).toBeInTheDocument();
    expect(screen.getByText("예정 2")).toBeInTheDocument();
    const members = screen.getByRole("region", { name: "팀원 2명" });
    expect(within(members).getByRole("link", { name: "가수강" })).toHaveAttribute(
      "href",
      "/admin/academy/students/s1?cohort=c12",
    );
    expect(within(members).getByText("미가입")).toBeInTheDocument();
  });

  it("팀원 추가는 고른 수강생을 차례로 넣고, 빼기는 확인 후 뺀다", async () => {
    const calls = mockApi();
    await renderRoute("/admin/cohorts/c12/mentoring/teams/t1");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "팀원 추가" }));
    const panel = await screen.findByRole("dialog", { name: "팀원 추가" });
    await user.click(await within(panel).findByRole("checkbox", { name: "라수강" }));
    await user.click(within(panel).getByRole("checkbox", { name: "마수강" }));
    await user.click(within(panel).getByRole("button", { name: "넣기" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.path === "add").map((c) => c.body)).toEqual([
        { student_id: "s4" },
        { student_id: "s5" },
      ]),
    );
    expect(await screen.findByText("팀원 2명을 넣었어요")).toBeInTheDocument();

    const row = screen.getByRole("link", { name: "가수강" }).parentElement as HTMLElement;
    await user.click(within(row).getByRole("button", { name: "빼기" }));
    const dialog = await screen.findByRole("dialog", { name: "가수강님을 알파에서 뺄까요?" });
    await user.click(within(dialog).getByRole("button", { name: "빼기" }));
    await waitFor(() => expect(calls.map((c) => c.path)).toContain("remove:s1"));
  });

  it("수정 패널에서 담당 멘토를 바꾸면 대기 예약 취소를 알리고 저장한다", async () => {
    const calls = mockApi();
    await renderRoute("/admin/cohorts/c12/mentoring/teams/t1");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "수정" }));
    const panel = await screen.findByRole("dialog", { name: "알파 수정" });
    await user.click(within(panel).getByRole("combobox", { name: "담당 멘토" }));
    await user.click(await screen.findByRole("option", { name: "이멘토" }));
    expect(within(panel).getByText("대기 중인 팀 예약 1건이 취소돼요")).toBeInTheDocument();
    await user.click(within(panel).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(calls).toContainEqual({ path: "update", body: { mentor_id: "m2" } }));
    expect(await screen.findByText("팀을 수정했어요. 대기 중인 팀 예약 1건을 취소했어요")).toBeInTheDocument();
  });

  it("삭제: 계좌·신청이 있는 팀은 지울 수 없다는 이유를 보여 준다", async () => {
    mockApi({ deleteError: "team_in_use" });
    await renderRoute("/admin/cohorts/c12/mentoring/teams/t1");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "더보기" }));
    await user.click(await screen.findByRole("menuitem", { name: "팀 삭제" }));
    const dialog = await screen.findByRole("dialog", { name: "알파을 삭제할까요?" });
    await user.click(within(dialog).getByRole("button", { name: "삭제" }));
    expect(await within(dialog).findByText("시간 계좌나 신청 기록이 있는 팀은 삭제할 수 없어요.")).toBeInTheDocument();
  });

  it("삭제하면 팀 멘토링으로 돌아간다", async () => {
    const calls = mockApi();
    const { router } = await renderRoute("/admin/cohorts/c12/mentoring/teams/t1");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "더보기" }));
    await user.click(await screen.findByRole("menuitem", { name: "팀 삭제" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "삭제" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/admin/cohorts/c12/mentoring/teams"));
    expect(calls.map((c) => c.path)).toContain("delete");
  });

  it("시간 계좌 탭: 요약·원장, 지급·차감 조정과 기간 수정", async () => {
    const calls = mockApi();
    await renderRoute("/admin/cohorts/c12/mentoring/teams/t1?tab=account");
    const user = userEvent.setup();
    const ledger = await screen.findByRole("table", { name: "지급·차감 내역" });
    expect(within(ledger).getByText("팀 기본 지급")).toBeInTheDocument();
    expect(within(ledger).getByText("차감 예정")).toBeInTheDocument();
    expect(within(ledger).getByText("−60분")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "지급·차감 조정" }));
    const panel = await screen.findByRole("dialog", { name: "지급·차감 조정" });
    await user.click(within(panel).getByRole("radio", { name: "차감" }));
    await user.type(within(panel).getByLabelText("시간"), "4");
    expect(within(panel).getByText("부족")).toBeInTheDocument();
    await user.clear(within(panel).getByLabelText("시간"));
    await user.type(within(panel).getByLabelText("시간"), "2");
    await user.type(within(panel).getByLabelText("사유"), "중복 지급 회수");
    await user.click(within(panel).getByRole("button", { name: "차감" }));
    await waitFor(() =>
      expect(calls.find((c) => c.path === "adjust")?.body).toEqual({ minutes: -120, reason: "중복 지급 회수" }),
    );
    expect(calls.find((c) => c.path === "adjust")?.key).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "기간 수정" }));
    const validity = await screen.findByRole("dialog", { name: "사용 기간 수정" });
    const until = within(validity).getByLabelText("사용 종료일");
    await user.clear(until);
    await user.type(until, "2027-01-31");
    await user.click(within(validity).getByRole("button", { name: "저장" }));
    await waitFor(() =>
      expect(calls).toContainEqual({ path: "validity", body: { valid_from: "2026-09-01", valid_until: "2027-01-31" } }),
    );
  });

  it("계좌가 없으면 [시간 지급], 조회 권한만 있으면 버튼이 없다", async () => {
    mockApi({ team: { ...TEAM, account: null }, access: access(["mentoring.team.read"]) });
    await renderRoute("/admin/cohorts/c12/mentoring/teams/t1?tab=account");
    expect(await screen.findByText("아직 팀 시간을 지급하지 않았어요")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "시간 지급" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "수정" })).not.toBeInTheDocument();
  });

  it("없는 팀이면 안내한다", async () => {
    mockApi({ team: null });
    await renderRoute("/admin/cohorts/c12/mentoring/teams/t9");
    expect(await screen.findByText("팀을 찾을 수 없어요")).toBeInTheDocument();
  });
});
