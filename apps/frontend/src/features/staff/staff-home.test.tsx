import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { StaffAccess } from "./api";
import type { AdminHome } from "./home-api";

const ACCESS: StaffAccess = {
  is_super_admin: true,
  position: null,
  permissions: [],
  cohorts: [],
};
const COHORT = { id: "c8", bootcamp_name: "헬스케어", cohort_number: 8 };
const HOME: AdminHome = {
  approvals: { students: 3, mentors: 0, staff: 1 },
  mentoring: [
    {
      cohort: COHORT,
      pending_requests: 2,
      unrecorded: 1,
      low_balance: 0,
      ungranted: 28,
      unassigned: 0,
      recording_failed: 1,
    },
  ],
  contracts: { draft: 2, in_progress: 0, ending_soon: 1 },
  settlements: [
    { cohort: COHORT, month: "2026-10", open_settlements: 0, unsettled_sessions: 4 },
    { cohort: COHORT, month: "2026-11", open_settlements: 2, unsettled_sessions: 0 },
  ],
};

function mockHome(home: AdminHome, access: StaffAccess = ACCESS) {
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(access)),
    http.get(apiUrl("/api/v1/admin/home"), () => HttpResponse.json(home)),
  );
}

describe("운영진 홈 처리할 일 (FE-14b, F109)", () => {
  beforeEach(() => {
    resetAuth();
    mockSignedIn(makeMe({ name: "김관리", email: "boss@nextrunners.co.kr", account_type: "STAFF" }));
  });

  it("가입 승인·계약·정산 카드와 멘토링 기수별 표를 건수만 보여 주고, 0건 항목은 숨긴다", async () => {
    mockHome(HOME);
    await renderRoute("/admin");

    const approvals = await screen.findByRole("region", { name: "가입 승인 대기" });
    expect(within(approvals).getByRole("link", { name: /수강생/ })).toHaveTextContent("3건");
    expect(within(approvals).queryByText("멘토·강사")).not.toBeInTheDocument();
    expect(within(approvals).getByRole("link", { name: /운영진/ })).toHaveAttribute(
      "href",
      "/admin/members/approvals?tab=staff",
    );

    const contracts = screen.getByRole("region", { name: "계약" });
    expect(within(contracts).getByRole("link", { name: /작성 중/ })).toHaveTextContent("2건");
    expect(within(contracts).queryByText("서명 대기")).not.toBeInTheDocument();
    expect(within(contracts).getByRole("link", { name: /30일 안에 끝나는 계약/ })).toHaveAttribute(
      "href",
      "/admin/administration/contracts",
    );

    const settlements = screen.getByRole("region", { name: "정산 마감 대기" });
    const october = within(settlements).getByRole("link", { name: /2026년 10월/ });
    expect(october).toHaveTextContent("집계 안 된 세션 4");
    expect(october).not.toHaveTextContent("마감 안 한 정산서");
    expect(october).toHaveAttribute("href", "/admin/administration/settlements?cohort=c8&month=2026-10");
    expect(within(settlements).getByRole("link", { name: /2026년 11월/ })).toHaveTextContent("마감 안 한 정산서 2");

    const row = within(screen.getByRole("table", { name: "멘토링 할 일" })).getByRole("row", { name: "헬스케어 8기" });
    expect(within(row).getByRole("link", { name: "헬스케어 8기 승인 대기 예약 2건" })).toHaveAttribute(
      "href",
      "/admin/mentoring/reservations?cohort=c8&tab=pending",
    );
    expect(within(row).getByRole("link", { name: "헬스케어 8기 기록 미제출 1건" })).toHaveAttribute(
      "href",
      "/admin/mentoring/reservations?cohort=c8&tab=unrecorded",
    );
    expect(within(row).getByRole("link", { name: "헬스케어 8기 시간 미지급 28건" })).toHaveAttribute(
      "href",
      "/admin/mentoring/dashboard?cohort=c8",
    );
    expect(within(row).queryByRole("link", { name: /남은 시간 부족/ })).not.toBeInTheDocument();
  });

  it("권한 없는 섹션(null)은 빠지고, 카드의 일이 모두 0이면 카드 안에 안내한다", async () => {
    mockHome({
      approvals: { students: 0, mentors: null, staff: null },
      mentoring: null,
      contracts: { draft: 0, in_progress: 1, ending_soon: 0 },
      settlements: null,
    });
    await renderRoute("/admin");
    const approvals = await screen.findByRole("region", { name: "가입 승인 대기" });
    expect(approvals).toHaveTextContent("처리할 일이 없어요");
    expect(screen.getByRole("region", { name: "계약" })).toHaveTextContent("서명 대기");
    expect(screen.queryByRole("region", { name: "정산 마감 대기" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "멘토링 할 일" })).not.toBeInTheDocument();
  });

  it("모든 할 일이 0이면 '처리할 일이 없어요'를 보여 준다", async () => {
    mockHome({
      approvals: { students: 0, mentors: 0, staff: 0 },
      mentoring: [],
      contracts: { draft: 0, in_progress: 0, ending_soon: 0 },
      settlements: [],
    });
    await renderRoute("/admin");
    expect(await screen.findByRole("heading", { name: "처리할 일이 없어요" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "가입 승인 대기" })).not.toBeInTheDocument();
  });

  it("불러오지 못하면 다시 시도할 수 있다", async () => {
    let calls = 0;
    server.use(
      http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(ACCESS)),
      http.get(apiUrl("/api/v1/admin/home"), () => {
        calls += 1;
        return calls === 1 ? HttpResponse.json({}, { status: 500 }) : HttpResponse.json(HOME);
      }),
    );
    await renderRoute("/admin");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /다시 시도/ }));
    expect(await screen.findByRole("region", { name: "가입 승인 대기" })).toBeInTheDocument();
  });
});
