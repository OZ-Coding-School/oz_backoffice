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
  permissions: ["mentoring.settlement.read", "mentoring.settlement.close"].map((code) => ({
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
const DRAFT = {
  id: "st1",
  mentor_id: "m1",
  mentor_name: "김멘토",
  cohort_id: "c12",
  bootcamp_name: "백엔드 부트캠프",
  cohort_number: 12,
  month: "2026-11",
  status: "DRAFT",
  session_count: 12,
  total_minutes: 660,
  total_amount: 330000,
  closed_at: null,
};

test("행정 업무 > 멘토링 정산: 메뉴 → 정산서 고르기 → 마감 (FE-22a)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  let closed = false;
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) => route.fulfill({ json: ACCESS }));
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/settlements?**", (route) =>
    route.fulfill({
      json: [closed ? { ...DRAFT, status: "CLOSED", closed_at: "2026-12-01T03:00:00Z" } : DRAFT],
    }),
  );
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/settlements/close", (route) => {
    closed = true;
    return route.fulfill({ json: { applied: true, settlements: [DRAFT], already_closed: [], unrecorded: [] } });
  });

  await page.goto("/admin");
  await page.getByRole("navigation", { name: "모듈" }).getByRole("link", { name: "행정 업무" }).click();
  await page.getByRole("navigation", { name: "메뉴" }).getByRole("link", { name: "멘토링 정산" }).click();
  await expect(page).toHaveURL(/\/admin\/administration\/settlements\?cohort=c12/);
  const row = page.getByRole("row", { name: "김멘토" });
  await row.getByRole("checkbox", { name: "김멘토 고르기" }).click();
  await page.getByRole("button", { name: "마감", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "마감", exact: true }).click();
  await expect(page.getByText("정산서 1개를 마감했어요")).toBeVisible();
  await expect(row.getByText("마감", { exact: true })).toBeVisible();
});

test("멘토링 정산: 행 → 정산서 패널 → CSV 내려받기 (FE-22b)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) => route.fulfill({ json: ACCESS }));
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/settlements?**", (route) => route.fulfill({ json: [DRAFT] }));
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/settlements/st1", (route) =>
    route.fulfill({ json: { ...DRAFT, items: [] } }),
  );
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/settlements/st1/export.csv**", (route) =>
    route.fulfill({ body: "﻿과정,기수\n", headers: { "content-type": "text/csv; charset=utf-8" } }),
  );

  await page.goto("/admin/administration/settlements?cohort=c12&month=2026-11");
  await page.getByRole("button", { name: "김멘토" }).click();
  const panel = page.getByRole("dialog", { name: "김멘토 정산서" });
  await expect(panel.getByText("정산서에 들어간 세션이 없어요.")).toBeVisible();
  await panel.getByRole("button", { name: "CSV" }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("dialog", { name: "CSV 내보내기" }).getByRole("button", { name: "내려받기" }).click();
  expect((await download).suggestedFilename()).toBe("멘토링정산_2026-11_김멘토.csv");
});
