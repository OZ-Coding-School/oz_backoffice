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
const ACCESS = { is_super_admin: true, position: null, permissions: [], cohorts: [] };

const item = (kind: string, state = "connected", error: string | null = null) => ({
  kind,
  state,
  error,
  details: { scopes: [], holiday_years: [] },
  env: { driver: null, missing: [] },
  last_success: null,
  last_failure: null,
});
const KINDS = ["slack", "discord", "hrd", "google", "airtable", "data_go_kr"];

test("설정 > 외부 연결: 오류 카드를 다시 점검 (FA-2)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  let checked = false;
  const overview = () => ({
    checked_at: checked ? "2026-12-17T09:20:00Z" : "2026-12-17T09:10:00Z",
    items: KINDS.map((k) => (k === "hrd" && !checked ? item(k, "error", "timeout") : item(k))),
  });
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) => route.fulfill({ json: ACCESS }));
  await page.route("**/api/v1/admin/integrations", (route) => route.fulfill({ json: overview() }));
  await page.route("**/api/v1/admin/integrations/check", (route) => {
    checked = true;
    return route.fulfill({ json: overview() });
  });

  await page.goto("/admin");
  await page.getByRole("navigation", { name: "모듈" }).getByRole("link", { name: "설정" }).click();
  await page.getByRole("navigation", { name: "메뉴" }).getByRole("link", { name: "외부 연결" }).click();
  const hrd = page.getByRole("region", { name: "HRD-Net" });
  await expect(hrd.getByRole("alert")).toContainText("응답 없음 (timeout)");
  await expect(page.getByText("6개 중 1개 확인 필요 · 점검 12월 17일 18:10")).toBeVisible();
  await page.getByRole("button", { name: "다시 점검" }).click();
  await expect(page.getByText("6개 모두 정상 · 점검 12월 17일 18:20")).toBeVisible();
  await expect(hrd.getByRole("alert")).toHaveCount(0);
});
