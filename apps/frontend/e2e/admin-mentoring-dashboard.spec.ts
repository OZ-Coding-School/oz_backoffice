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
  permissions: ["mentoring.dashboard.read", "mentoring.request.read"].map((code) => ({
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
const zero = { scheduled: 0, completed: 0, no_show: 0, canceled: 0, total: 0 };
const balance = { account_count: 0, total_minutes: 0, held_minutes: 0, used_minutes: 0, remaining_minutes: 0 };
const group = { total: 0, items: [] };

test("멘토링 > 대시보드: 레일 멘토링 → 대시보드, 날짜를 누르면 그날 일정 (FE-23)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) => route.fulfill({ json: ACCESS }));
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/dashboard?**", (route) => {
    const month = new URL(route.request().url()).searchParams.get("month") ?? "";
    return route.fulfill({
      json: {
        month,
        summary: { ...zero, scheduled: 1, total: 1, completion_rate: 0, pending_requests: 0, unrecorded: 0 },
        mentors: [],
        days: [{ date: `${month}-15`, ...zero, scheduled: 1, total: 1 }],
        one_on_one: balance,
        team: balance,
        todos: { unrecorded: group, low_balance: group, ungranted: group, unassigned: group, recording_failed: group },
      },
    });
  });
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/sessions?**", (route) => {
    const from = new URL(route.request().url()).searchParams.get("from") ?? "";
    const items =
      from.slice(8, 10) === "15"
        ? [
            {
              id: "se1",
              status: "SCHEDULED",
              title: "제목",
              topic: "포트폴리오 리뷰",
              starts_at: `${from.slice(0, 10)}T05:00:00Z`,
              ends_at: `${from.slice(0, 10)}T06:00:00Z`,
              request_id: "r1",
              team_id: null,
              team_label: null,
              requester_name: "가수강",
              mentor_display_name: "멘토K",
            },
          ]
        : [];
    return route.fulfill({ json: { items, total: items.length, limit: 100, offset: 0 } });
  });

  await page.goto("/admin");
  await page.getByRole("navigation", { name: "모듈" }).getByRole("link", { name: "멘토링" }).click();
  await expect(page).toHaveURL(/\/admin\/cohorts\/c12\/mentoring\/dashboard/);
  await page.getByRole("gridcell", { name: /세션 1건/ }).click();
  await expect(page.getByRole("link", { name: /포트폴리오 리뷰/ })).toBeVisible();
});
