import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { AdminRequest } from "./team-activity-api";
import type { CohortAssignment } from "./teams-api";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const ALL = ["mentoring.request.read", "mentoring.request.cancel", "mentoring.assignment.read"];

function access(codes = ALL): StaffAccess {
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

function request(overrides: Partial<AdminRequest> = {}): AdminRequest {
  return {
    id: "r1",
    status: "PENDING",
    team_id: null,
    team_label: null,
    requester_id: "s1",
    requester_name: "가수강",
    mentor_id: "m1",
    mentor_display_name: "멘토K",
    mentor_headline: null,
    topic: "이력서 첨삭",
    detail: "봐 주세요",
    desired_times: ["2026-12-03T10:00:00Z"],
    duration: 60,
    reject_reason: null,
    rejected_at: null,
    cancel_reason: null,
    canceled_at: null,
    canceled_by: null,
    session: null,
    balance: { state: "HELD", minutes: 60 },
    replaced_request_id: null,
    created_at: "2026-11-28T01:00:00Z",
    cohort_id: "c12",
    bootcamp_name: "백엔드 부트캠프",
    cohort_number: 12,
    requester_status: "ENROLLED",
    mentor_name: "김멘토",
    ...overrides,
  };
}

const UNRECORDED = request({
  id: "r2",
  status: "APPROVED",
  topic: "ERD 리뷰",
  team_id: "t1",
  team_label: "알파",
  session: {
    id: "se1",
    starts_at: "2026-11-20T10:00:00Z",
    ends_at: "2026-11-20T11:00:00Z",
    status: "SCHEDULED",
    recorded: false,
  },
  balance: { state: "USED", minutes: 60 },
});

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

function mockApi(opts: { access?: StaffAccess } = {}) {
  const queries: URLSearchParams[] = [];
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(opts.access ?? access())),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentor-assignments"), () =>
      HttpResponse.json([assignment("m1", "김멘토", "멘토K"), assignment("m2", "이멘토", "이멘토")]),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/requests"), ({ request: req }) => {
      const url = new URL(req.url);
      queries.push(url.searchParams);
      const unrecorded = url.searchParams.get("view") === "unrecorded";
      const items = unrecorded ? [UNRECORDED] : [request(), UNRECORDED];
      return HttpResponse.json({
        items,
        total: items.length,
        limit: 20,
        offset: 0,
        counts: { PENDING: 1, APPROVED: 1, REJECTED: 0, CANCELED: 2, unrecorded: 1 },
      });
    }),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/sessions/{session_id}"), () =>
      HttpResponse.json({ error: { code: "x", message: "x" } }, { status: 500 }),
    ),
  );
  return queries;
}

beforeEach(() => {
  resetAuth();
  mockSignedIn(ADMIN);
});

describe("멘토링 > 예약 관리 (FE-21·F102-2)", () => {
  it("메뉴는 현재 기수로 보내고, 전체 탭이 먼저이며 탭마다 건수, 확정 예약은 기록 미제출 표시", async () => {
    mockApi();
    const { router } = await renderRoute("/admin/mentoring/reservations");
    await waitFor(() => expect(router.state.location.pathname).toBe("/admin/cohorts/c12/mentoring/reservations"));
    const tabs = await screen.findByRole("navigation", { name: "예약 상태" });
    expect(await within(tabs).findByRole("link", { name: "전체 4" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: "반려·취소 2" })).toBeInTheDocument();
    expect(within(tabs).getByRole("link", { name: "기록 미제출 1" })).toBeInTheDocument();
    const row = screen.getByRole("row", { name: "ERD 리뷰" });
    expect(within(row).getByText("기록 미제출")).toBeInTheDocument();
    expect(within(row).getByText("알파 · 멘토K")).toBeInTheDocument();
  });

  it("탭·종류·멘토·검색을 조회 조건과 주소에 남긴다", async () => {
    const queries = mockApi();
    const { router } = await renderRoute("/admin/cohorts/c12/mentoring/reservations");
    const user = userEvent.setup();
    const tabs = await screen.findByRole("navigation", { name: "예약 상태" });
    await user.click(within(tabs).getByRole("link", { name: "반려·취소 2" }));
    await waitFor(() => expect(queries.at(-1)?.getAll("status")).toEqual(["REJECTED", "CANCELED"]));

    await user.click(screen.getByRole("radio", { name: "팀" }));
    await waitFor(() => expect(queries.at(-1)?.get("kind")).toBe("team"));

    await user.click(screen.getByRole("combobox", { name: "멘토" }));
    await user.click(await screen.findByRole("option", { name: "멘토K (김멘토)" }));
    await waitFor(() => expect(queries.at(-1)?.get("mentor_id")).toBe("m1"));

    await user.type(screen.getByRole("textbox", { name: "예약 검색" }), "ERD");
    await waitFor(() => expect(queries.at(-1)?.get("q")).toBe("ERD"));
    expect(router.state.location.search).toMatchObject({ tab: "closed", kind: "team", mentor: "m1", q: "ERD" });
  });

  it("기록 미제출 탭은 view=unrecorded로 조회하고, 행을 누르면 예약 패널", async () => {
    const queries = mockApi();
    const { router } = await renderRoute("/admin/cohorts/c12/mentoring/reservations?tab=unrecorded");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("row", { name: "ERD 리뷰" }));
    expect(queries.at(-1)?.get("view")).toBe("unrecorded");
    expect(await screen.findByRole("dialog", { name: "ERD 리뷰" })).toBeInTheDocument();
    expect(router.state.location.search).toMatchObject({ tab: "unrecorded", request: "r2" });
  });

  it("배정 조회 권한이 없으면 멘토 선택을 숨긴다", async () => {
    mockApi({ access: access(["mentoring.request.read"]) });
    await renderRoute("/admin/cohorts/c12/mentoring/reservations");
    expect(await screen.findByRole("row", { name: "이력서 첨삭" })).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "멘토" })).not.toBeInTheDocument();
  });
});
