import { expect, test } from "@playwright/test";

const ME = {
  id: "u1",
  email: "student@gmail.com",
  name: "가수강",
  account_type: "STUDENT",
  phone_number: "01012345678",
  approval_status: "APPROVED",
  approved_at: "2026-11-16T01:00:00Z",
  is_super_admin: false,
};
const ENROLLMENT = {
  student_id: "st12",
  cohort_id: "c12",
  bootcamp_id: "b1",
  bootcamp_name: "초격차 백엔드",
  cohort_number: 12,
  cohort_status: "ONGOING",
  start_date: "2026-10-01",
  end_date: "2027-03-31",
  status: "ENROLLED",
  enrolled_at: "2026-10-01",
  ended_at: null,
};
const SUMMARY = {
  cohort_id: "c12",
  periods: [],
  total_count: 6,
  earned_count: 3,
  used_count: 0,
  pending_count: 0,
  refund_pending_count: 0,
  remaining_count: 6,
  approved_count: 0,
  unused_count: 3,
  next_earn_date: "2027-01-01",
  selectable_days: [
    { date: "2027-01-04", state: "AVAILABLE" },
    { date: "2027-01-05", state: "AVAILABLE" },
    { date: "2027-01-06", state: "OCCUPIED" },
  ],
};
const FORM = {
  name: "가수강",
  birth_date: "2001-03-14",
  course_name: "초격차 백엔드 양성과정",
  cohort_number: 12,
  written_on: "2026-12-30",
  default_reason: "개인 사정으로 인한 휴가",
};

// 한국 밖 시간대에서도 KST 날짜가 맞는지 본다
test.use({ timezoneId: "America/Los_Angeles" });

test("데스크톱: 출결 › 신청하기에서 날짜·사유를 고르고 서명해 휴가를 신청한다 (V19)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  let body = "";
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ME }));
  await page.route("**/api/v1/me/enrollments", (route) => route.fulfill({ json: [ENROLLMENT] }));
  await page.route("**/api/v1/me/mentoring/settings**", (route) =>
    route.fulfill({
      json: { cohort_id: "c12", allow_1_on_1: false, allow_team_mentoring: false, allowed_duration: 60 },
    }),
  );
  await page.route("**/api/v1/me/mentoring/chat/**", (route) =>
    route.fulfill({ json: { items: [], total: 0, limit: 50, offset: 0 } }),
  );
  await page.route("**/api/v1/me/vacations/summary**", (route) => route.fulfill({ json: SUMMARY }));
  await page.route("**/api/v1/me/vacations/form**", (route) => route.fulfill({ json: FORM }));
  await page.route("**/api/v1/me/vacations/check", (route) =>
    route.fulfill({ json: { days: ["2027-01-04", "2027-01-05"], day_count: 2 } }),
  );
  const request = {
    id: "v1",
    cohort_id: "c12",
    status: "PENDING",
    start_date: "2027-01-04",
    end_date: "2027-01-05",
    day_count: 2,
    active_day_count: 2,
    reason: "병원 진료",
    created_at: "2026-12-30T05:02:00Z",
    decided_at: null,
    reject_reason: null,
    canceled_at: null,
    hrd_processed_at: null,
    days: [],
    cancellations: [],
  };
  await page.route("**/api/v1/me/vacations", (route) => {
    body = route.request().postDataBuffer()?.toString("utf8") ?? "";
    return route.fulfill({ status: 201, json: request });
  });
  await page.route("**/api/v1/me/vacations/v1", (route) => route.fulfill({ json: request }));

  await page.goto("/");
  await page.getByRole("navigation", { name: "메뉴" }).first().getByRole("link", { name: "신청하기" }).click();
  await expect(page).toHaveURL(/\/attendance\/apply$/);
  await page.getByRole("radio", { name: /휴가 신청/ }).click();
  await page.getByRole("button", { name: "다음", exact: true }).click();

  await page.getByRole("button", { name: /1월 4일/ }).click();
  await page.getByRole("button", { name: /1월 5일/ }).click();
  await expect(page.getByRole("region", { name: "선택한 날짜" })).toContainText("1/4(월) ~ 1/5(화)");
  await page.getByRole("button", { name: "다음", exact: true }).click();

  await page.getByLabel("휴가 사유 (선택)").fill("병원 진료");
  await page.getByRole("button", { name: "다음", exact: true }).click();

  await expect(page.getByRole("img", { name: "휴가신청서 미리보기" })).toContainText("2027.01.04 ~ 2027.01.05(2일)");
  await expect(page.getByRole("button", { name: "신청하기" })).toBeDisabled();
  await page.getByRole("button", { name: "눌러서 서명" }).click();
  const pad = page.getByLabel("서명 칸");
  // 창이 열리는 애니메이션이 끝난 뒤 칸 위치를 잰다
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== "running"));
  const box = (await pad.boundingBox())!;
  await page.mouse.move(box.x + box.width * 0.3, box.y + box.height * 0.5);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.3, { steps: 5 });
  await page.mouse.move(box.x + box.width * 0.7, box.y + box.height * 0.6, { steps: 5 });
  await page.mouse.up();
  // 신청서에 들어갈 자리에서 크기를 줄이고 화살표 키로 옮긴다 (V22)
  const place = page.getByRole("group", { name: /서명 위치/ });
  await expect(place).toBeVisible();
  await page.getByRole("slider", { name: /크기/ }).fill("0.6");
  await expect(page.getByText("60%")).toBeVisible();
  await place.press("ArrowRight");
  await page.getByRole("button", { name: "서명 완료" }).click();
  await expect(page.getByText("서명을 넣었어요.")).toBeVisible();
  await page.getByRole("button", { name: "신청하기" }).click();

  await expect(page.getByRole("heading", { name: "휴가를 신청했어요" })).toBeVisible();
  await expect(page).toHaveURL(/step=done&id=v1/);
  expect(body).toContain('name="signature"; filename="signature.png"');
  expect(body).toContain("Content-Type: image/png");
  expect(body).toContain("병원 진료");
});
