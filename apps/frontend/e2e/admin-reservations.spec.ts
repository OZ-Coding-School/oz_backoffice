import { expect, test } from "@playwright/test";

const ADMIN = {
  id: "u0",
  email: "boss@nextrunners.co.kr",
  name: "김관리",
  account_type: "STAFF",
  phone_number: null,
  approval_status: "APPROVED",
  approved_at: "2026-11-01T01:00:00Z",
  is_super_admin: true,
};
const ACCESS = {
  is_super_admin: true,
  position: null,
  permissions: ["mentoring.request.read", "mentoring.team.read"].map((code) => ({
    code,
    is_global: true,
    bootcamp_ids: [],
    cohort_ids: [],
  })),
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
const REQUEST = {
  id: "r2",
  status: "APPROVED",
  team_id: null,
  team_label: null,
  requester_id: "s1",
  requester_name: "가수강",
  mentor_id: "m1",
  mentor_display_name: "멘토K",
  mentor_headline: null,
  topic: "ERD 리뷰",
  detail: "테이블 관계를 봐 주세요",
  desired_times: ["2026-11-20T10:00:00Z"],
  duration: 60,
  reject_reason: null,
  rejected_at: null,
  cancel_reason: null,
  canceled_at: null,
  canceled_by: null,
  session: {
    id: "se1",
    starts_at: "2026-11-20T10:00:00Z",
    ends_at: "2026-11-20T11:00:00Z",
    status: "SCHEDULED",
    recorded: false,
  },
  balance: { state: "HELD", minutes: 60 },
  replaced_request_id: null,
  created_at: "2026-11-18T01:00:00Z",
  cohort_id: "c12",
  bootcamp_name: "백엔드 부트캠프",
  cohort_number: 12,
  requester_status: "ENROLLED",
  mentor_name: "김멘토",
};

test("멘토링 > 예약 관리: 메뉴 → 기록 미제출 탭 → 예약 패널 (FE-21)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const views: (string | null)[] = [];
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) => route.fulfill({ json: ACCESS }));
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/requests?**", (route) => {
    const view = new URL(route.request().url()).searchParams.get("view");
    views.push(view);
    return route.fulfill({
      json: {
        items: [REQUEST],
        total: 1,
        limit: 20,
        offset: 0,
        counts: { PENDING: 0, APPROVED: 1, REJECTED: 0, CANCELED: 0, unrecorded: 1 },
      },
    });
  });
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/sessions/se1", (route) =>
    route.fulfill({ status: 404, json: { error: { code: "session_not_found", message: "x" } } }),
  );

  await page.goto("/admin");
  await page.getByRole("navigation", { name: "모듈" }).getByRole("link", { name: "멘토링" }).click();
  await page.getByRole("navigation", { name: "메뉴" }).getByRole("link", { name: "예약 관리" }).click();
  await expect(page).toHaveURL(/\/admin\/cohorts\/c12\/mentoring\/reservations$/);
  const tabs = page.getByRole("navigation", { name: "예약 상태" });
  await tabs.getByRole("link", { name: "기록 미제출 1" }).click();
  await expect.poll(() => views.at(-1)).toBe("unrecorded");
  await page.getByRole("row", { name: "ERD 리뷰" }).click();
  await expect(page.getByRole("dialog", { name: "ERD 리뷰" }).getByText("테이블 관계를 봐 주세요")).toBeVisible();
});
