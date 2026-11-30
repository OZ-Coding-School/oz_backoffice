import { expect, test, type Page } from "@playwright/test";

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
const REQUEST = {
  // 승인된 신청 (세션 s1)
  id: "r1",
  status: "APPROVED",
  team_id: null,
  team_label: null,
  requester_id: "st12",
  requester_name: "가수강",
  mentor_id: "m1",
  mentor_display_name: "멘토K",
  mentor_headline: "네이버 백엔드 7년차",
  topic: "Django ORM 질문",
  detail: "## 질문 정리\n\n- N+1 문제",
  desired_times: ["2026-11-24T10:00:00Z"],
  duration: 60,
  reject_reason: null,
  rejected_at: null,
  cancel_reason: null,
  canceled_at: null,
  canceled_by: null,
  session: {
    id: "s1",
    starts_at: "2026-11-20T05:00:00Z",
    ends_at: "2026-11-20T06:00:00Z",
    status: "SCHEDULED",
    recorded: false,
  },
  balance: { state: "USED", minutes: 60 },
  replaced_request_id: null,
  created_at: "2026-11-16T01:02:00Z",
};

const SCHEDULED = {
  id: "s1",
  status: "SCHEDULED",
  title: "멘토K 멘토링 3회차",
  topic: "포트폴리오 리뷰",
  detail: "README 질문",
  starts_at: "2026-11-20T05:00:00Z",
  ends_at: "2026-11-20T06:00:00Z",
  request_id: "r1",
  team_id: null,
  team_label: null,
  requester_id: "st12",
  requester_name: "가수강",
  mentor_id: "m1",
  mentor_display_name: "멘토K",
  mentor_headline: "네이버 백엔드 7년차",
  participants: [{ student_id: "st12", name: "가수강" }],
  actual_started_at: null,
  actual_ended_at: null,
  cancel_reason: null,
  canceled_by: null,
  canceled_at: null,
  balance: { state: "HELD", minutes: 60 },
  approved_rank: 1,
  requested_at: "2026-11-14T13:30:00Z",
  google_meet_url: "https://meet.google.com/abc-defg-hij",
  summary: null,
  record_duration_minutes: null,
  recorded_at: null,
  created_at: "2026-11-14T13:40:00Z",
};
const COMPLETED = {
  ...SCHEDULED,
  id: "s2",
  request_id: "r2",
  status: "COMPLETED",
  title: "멘토K 멘토링 2회차",
  topic: "README 구성",
  starts_at: "2026-11-16T01:00:00Z",
  ends_at: "2026-11-16T02:00:00Z",
  actual_started_at: "2026-11-16T01:02:00Z",
  actual_ended_at: "2026-11-16T02:01:00Z",
  balance: { state: "USED", minutes: 60 },
  google_meet_url: null,
  summary: "## 오늘 다룬 것\n\n- README 첫 화면 정리",
  record_duration_minutes: 60,
  recorded_at: "2026-11-16T02:20:00Z",
};

/** 지난 멘토링 예약 (세션 s2) */
const DONE_REQUEST = {
  ...REQUEST,
  id: "r2",
  topic: "README 구성",
  session: {
    id: "s2",
    starts_at: "2026-11-16T01:00:00Z",
    ends_at: "2026-11-16T02:00:00Z",
    status: "COMPLETED",
    recorded: true,
  },
};

async function mockApi(page: Page) {
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ME }));
  await page.route("**/api/v1/me/enrollments", (route) => route.fulfill({ json: [ENROLLMENT] }));
  await page.route("**/api/v1/me/balances", (route) => route.fulfill({ json: [] }));
  // 내 예약 (F103·A119): 보기별로 나눈다
  await page.route("**/api/v1/me/mentoring/requests**", (route) => {
    const view = new URL(route.request().url()).searchParams.get("view");
    const items = view === "upcoming" ? [REQUEST] : view === "past" ? [DONE_REQUEST] : [];
    route.fulfill({
      json: {
        items,
        total: items.length,
        limit: 20,
        offset: 0,
        counts: { PENDING: 0, APPROVED: 2, REJECTED: 0, CANCELED: 0 },
        view_counts: { upcoming: 1, pending: 0, past: 1, closed: 0 },
      },
    });
  });
  await page.route("**/api/v1/mentoring/sessions/s1", (route) => route.fulfill({ json: SCHEDULED }));
  await page.route("**/api/v1/mentoring/sessions/s2", (route) => route.fulfill({ json: COMPLETED }));
  await page.route("**/api/v1/mentoring/requests/r1", (route) => route.fulfill({ json: REQUEST }));
  await page.route("**/api/v1/mentoring/requests/r2", (route) => route.fulfill({ json: DONE_REQUEST }));
  const artifact = { file_name: null, mime_type: "video/mp4", file_size: null, created_at: "2026-11-16T02:10:00Z" };
  await page.route("**/api/v1/mentoring/sessions/s2/artifacts", (route) =>
    route.fulfill({
      json: [
        {
          ...artifact,
          id: "v1",
          artifact_type: "VIDEO",
          conference_record: "c1",
          started_at: "2026-11-16T01:02:00Z",
          ended_at: "2026-11-16T01:40:00Z",
        },
        {
          ...artifact,
          id: "t1",
          artifact_type: "TRANSCRIPT",
          conference_record: "c1",
          started_at: null,
          ended_at: null,
        },
        { ...artifact, id: "n1", artifact_type: "SUMMARY", conference_record: "c1", started_at: null, ended_at: null },
        {
          ...artifact,
          id: "v2",
          artifact_type: "VIDEO",
          conference_record: "c2",
          started_at: "2026-11-16T01:41:00Z",
          ended_at: "2026-11-16T02:01:00Z",
        },
      ],
    }),
  );
  await page.route("**/api/v1/mentoring/sessions/s2/artifacts/*/link", (route) => {
    const id = route.request().url().split("/artifacts/")[1]!.split("/")[0];
    const path = `/api/v1/mentoring/artifacts/${id}/stream?token=tk`;
    return route.fulfill({
      json: { url: path, download_url: `${path}&download=1`, expires_at: "2026-11-16T05:00:00Z" },
    });
  });
  await page.route("**/api/v1/mentoring/artifacts/*/stream**", (route) => route.fulfill({ status: 404, body: "" }));
  await page.route("**/api/v1/mentoring/sessions/s2/artifacts/t1/entries", (route) =>
    route.fulfill({
      json: [
        {
          sequence: 0,
          speaker_name: "멘토K",
          text: "README부터 봐요",
          started_at: "2026-11-16T01:04:40Z",
          ended_at: null,
        },
      ],
    }),
  );
  await page.route("**/api/v1/mentoring/sessions/s2/artifacts/n1/markdown", (route) =>
    route.fulfill({ json: { artifact_id: "n1", markdown: "## 요약\n\n- README 첫 화면 정리" } }),
  );
}

test("데스크톱: 내 예약 → 다가오는 → 예약 상세의 세션 탭(Meet 입장)과 신청 내용 탭 (F103)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockApi(page);
  await page.goto("/");
  await page.getByRole("navigation", { name: "메뉴", exact: true }).getByRole("link", { name: "내 예약" }).click();
  await expect(page.getByRole("link", { name: "다가오는 1" })).toHaveAttribute("aria-current", "page");
  await page.getByRole("link", { name: "Django ORM 질문 · 예정" }).click();

  await expect(page.getByRole("heading", { name: "Django ORM 질문", level: 1 })).toBeVisible();
  await expect(page.getByRole("link", { name: "Meet 입장" })).toHaveAttribute(
    "href",
    "https://meet.google.com/abc-defg-hij",
  );
  await page.getByRole("navigation", { name: "예약 상세" }).getByRole("link", { name: "신청 내용" }).click();
  await expect(page).toHaveURL(/\/mentoring\/reservations\/r1\?tab=request$/);
  await expect(page.getByRole("heading", { name: "질문 정리" })).toBeVisible();
});

test("휴대폰: 하단 탭 내 예약 → 지난 멘토링 → 멘토 기록 (F103)", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApi(page);
  await page.goto("/");
  await page.getByRole("navigation", { name: "하단 메뉴" }).getByRole("link", { name: "내 예약" }).click();
  await page.getByRole("link", { name: "지난 멘토링 1" }).click();
  await page.getByRole("link", { name: "README 구성 · 완료" }).click();
  const record = page.getByRole("region", { name: "멘토 기록" });
  await expect(record.getByRole("heading", { name: "오늘 다룬 것" })).toBeVisible();
  await expect(page.getByText("1시간 차감 · 추가 차감 없음")).toBeVisible();
});

test("데스크톱: 완료 세션 다시 보기 — 녹화 고르기·전사본·스마트 메모 (F35)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockApi(page);
  await page.goto("/mentoring/sessions/s2"); // 예전 주소 → 예약 상세 세션 탭 (F103)
  await expect(page).toHaveURL(/\/mentoring\/reservations\/r2$/);
  const replay = page.getByRole("region", { name: "다시 보기" });
  await expect(replay.getByRole("group", { name: "녹화 플레이어" })).toBeVisible();
  await expect(replay.getByRole("radio", { name: "녹화 1 · 10:02 ~ 10:40" })).toHaveAttribute("aria-checked", "true");
  await expect(replay.getByText("README부터 봐요")).toBeVisible();
  await replay.getByRole("tab", { name: "스마트 메모" }).click();
  await expect(replay.getByRole("heading", { name: "요약" })).toBeVisible();
  await replay.getByRole("radio", { name: "녹화 2 · 10:41 ~ 11:01" }).click();
  await expect(replay.locator("video")).toHaveAttribute("src", /artifacts\/v2\/stream/);
});
