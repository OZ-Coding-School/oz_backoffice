import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl, errorBody } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import { deliveryErrorText, noticeBadge, peopleText, transitionText } from "./deliveries";
import type { Delivery, DeliveryDetail } from "./delivery-api";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const COHORT = {
  id: "c8",
  bootcamp_id: "b1",
  bootcamp_name: "헬스케어",
  cohort_number: 8,
  start_date: "2026-11-01",
  end_date: "2027-04-30",
  status: "ONGOING" as const,
};
const perm = (code: string) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [] });
const MANAGER: StaffAccess = {
  is_super_admin: false,
  position: null,
  permissions: [perm("attendance.delivery.read"), perm("attendance.delivery.manage")],
  cohorts: [COHORT],
};
const READER: StaffAccess = { ...MANAGER, permissions: [perm("attendance.delivery.read")] };

const D1 = "00000000-0000-7000-8000-000000000001";
const D2 = "00000000-0000-7000-8000-000000000002";

function item(id: string, extra: Partial<Delivery> = {}): Delivery {
  return {
    id,
    kind: "HISTORY_ALERT",
    channel: "SLACK",
    notice: "DAILY_BREAK_OVER",
    status: "SENT",
    error: null,
    created_at: "2026-12-23T02:22:00Z",
    sent_at: "2026-12-23T02:22:01Z",
    day: "2026-12-23",
    student_id: "s1",
    people: ["김민준"],
    preview: "1일 휴식 제한 초과 알림 · 휴식 누계 71분 (기준 70분)",
    manual_retries: 0,
    max_manual_retries: 3,
    reviewable: false,
    can_resend: false,
    ...extra,
  };
}

const UNCERTAIN = item(D1, { status: "UNCERTAIN", error: "lease_expired", reviewable: true, can_resend: true });
const SUMMARY = item(D2, {
  kind: "DAILY_SUMMARY",
  notice: "END_SUMMARY",
  student_id: null,
  people: ["김민준", "이도윤", "강재우"],
  preview: "12월 23일 출결 특이사항 · 외출 처리 대상 1명",
  created_at: "2026-12-23T09:51:00Z",
  sent_at: "2026-12-23T09:51:02Z",
});

function detail(d: Delivery, extra: Partial<DeliveryDetail> = {}): DeliveryDetail {
  return {
    ...d,
    attempts: 1,
    provider_channel_id: "C1",
    slack: {
      text: "1일 휴식 제한 초과 알림",
      blocks: [{ type: "section", text: { type: "mrkdwn", text: "⚠️ *1일 휴식 제한 초과 알림*" } }],
      color: "#f59e0b",
      mention_names: {},
    },
    dm_content: null,
    transitions: [
      { at: "2026-12-23T02:22:00Z", status: "PENDING", reason: null },
      { at: "2026-12-23T02:22:01Z", status: "SENDING", reason: null },
      { at: "2026-12-23T02:22:31Z", status: "UNCERTAIN", reason: "lease_expired" },
    ],
    history: {
      id: "00000000-0000-7000-8000-0000000000aa",
      type: "DAILY_BREAK_OVER",
      attend_date: "2026-12-23",
      occurred_at: "2026-12-23T02:22:00Z",
    },
    reviewed_at: null,
    reviewed_by_name: null,
    review_decision: null,
    ...extra,
  };
}

function mockApi({ access = MANAGER, items = [UNCERTAIN, SUMMARY], fail = false, opened = detail(UNCERTAIN) } = {}) {
  const queries: URLSearchParams[] = [];
  const reviews: unknown[] = [];
  let current = opened;
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(access)),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/deliveries"), ({ request }) => {
      queries.push(new URL(request.url).searchParams);
      if (fail) return HttpResponse.json(errorBody("internal_error"), { status: 500 });
      return HttpResponse.json({
        items,
        counts: { all: items.length, sent: 1, failed: 1, cancelled: 0 },
        tab_counts: { slack: 9, dm: 23 },
        next_cursor: null,
      });
    }),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/deliveries/{delivery_id}"), () =>
      HttpResponse.json(current),
    ),
    http.post(
      apiUrl("/api/v1/admin/cohorts/{cohort_id}/attendance/deliveries/{delivery_id}/review"),
      async ({ request }) => {
        const body = (await request.json()) as { action: string };
        reviews.push(body);
        current = detail(UNCERTAIN, {
          status: "SENT",
          error: null,
          reviewable: false,
          can_resend: false,
          reviewed_at: "2026-12-23T03:00:00Z",
          reviewed_by_name: "김관리",
          review_decision: "DELIVERED",
        });
        return HttpResponse.json(current);
      },
    ),
  );
  return { queries, reviews };
}

beforeEach(() => {
  resetAuth();
  mockSignedIn(ADMIN);
});

describe("발송 이력 도우미", () => {
  it("사람 칸: 한 명은 이름, 여러 명은 '외 N명', 없으면 '없음'", () => {
    expect(peopleText(["김민준"])).toBe("김민준");
    expect(peopleText(["김민준", "이도윤", "강재우"])).toBe("김민준 외 2명");
    expect(peopleText([])).toBe("없음");
    expect(peopleText(null)).toBe("—");
  });

  it("휴가 알림 종류 이름 (V16): DM은 채널로 가린다", () => {
    expect(noticeBadge({ channel: "SLACK", notice: "VACATION_REQUESTED" })).toEqual({
      label: "휴가 신청",
      variant: "violet",
    });
    expect(noticeBadge({ channel: "DISCORD", notice: "VACATION_STAFF_CANCELED" })).toEqual({
      label: "운영진 휴가 취소",
      variant: "destructive",
    });
    expect(noticeBadge({ channel: "DISCORD", notice: "VACATION_REFUNDED" }).label).toBe("휴가 취소 처리 완료");
    expect(noticeBadge({ channel: "DISCORD", notice: "BREAK_OVER_LIMIT" }).label).toBe("1회 휴식 초과");
  });

  it("사유 코드를 설명으로 바꾼다", () => {
    expect(deliveryErrorText("lease_expired")).toBe("작업이 멈춰 전달 여부를 모름");
    expect(deliveryErrorText("http_502")).toBe("서버가 오류로 답함 (502)");
    expect(deliveryErrorText("vacation_day")).toBe("승인된 휴가 날");
    expect(deliveryErrorText(null)).toBeNull();
    expect(transitionText("UNCERTAIN", "lease_expired")).toBe("30초 안에 결과가 기록되지 않음");
    expect(transitionText("PENDING", "manual_retry")).toBe("[다시 보내기]");
    expect(transitionText("SENT", null)).toBeNull();
  });
});

describe("출결 > 발송 이력 (FA-6)", () => {
  it("Slack 탭: 탭·상태 건수, 해당 인원, 상태 이름을 보여 준다", async () => {
    const { queries } = mockApi();
    renderRoute("/admin/attendance/deliveries?cohort=c8");

    expect(await screen.findByRole("heading", { name: "발송 이력" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Slack 알림 9" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "수강생 DM 23" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "전송 실패 1" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "해당 인원" })).toBeInTheDocument();

    const rows = screen.getAllByRole("row").slice(1);
    expect(rows[0]).toHaveTextContent("11:22");
    expect(rows[0]).toHaveTextContent("1일 휴식 초과");
    expect(rows[0]).toHaveTextContent("김민준");
    expect(rows[0]).toHaveTextContent("확인 필요");
    expect(rows[1]).toHaveTextContent("종료 요약");
    expect(rows[1]).toHaveTextContent("김민준 외 2명");
    expect(rows[1]).toHaveTextContent("전송 완료");
    expect(queries[0]?.get("tab")).toBe("SLACK");
    expect(queries[0]?.get("status")).toBe("ALL");
  });

  it("DM 탭과 상태 거르기는 주소와 요청에 반영된다", async () => {
    const { queries } = mockApi();
    const user = userEvent.setup();
    const { router } = await renderRoute("/admin/attendance/deliveries?cohort=c8");

    await user.click(await screen.findByRole("link", { name: "수강생 DM 23" }));
    await waitFor(() => expect(router.state.location.search).toMatchObject({ tab: "dm" }));
    expect(await screen.findByRole("columnheader", { name: "대상" })).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "전송 실패 1" }));
    await waitFor(() => expect(router.state.location.search).toMatchObject({ tab: "dm", status: "failed" }));
    await waitFor(() => expect(queries.at(-1)?.get("status")).toBe("FAILED"));
    expect(queries.at(-1)?.get("tab")).toBe("DM");
  });

  it("행 → 패널: 발송 정보·상태 이력, [전달됨]으로 처리한다", async () => {
    const { reviews } = mockApi();
    const user = userEvent.setup();
    renderRoute("/admin/attendance/deliveries?cohort=c8");

    await user.click(await screen.findByRole("button", { name: /1일 휴식 초과 12월 23일 11:22 발송 열기/ }));
    const panel = await screen.findByRole("dialog");
    expect(await within(panel).findByText("작업이 멈춰 전달 여부를 모름")).toBeInTheDocument();
    expect(within(panel).getByText("헬스케어 8기")).toBeInTheDocument();
    expect(within(panel).getByText("0 / 3")).toBeInTheDocument();
    expect(within(panel).getByRole("link", { name: /1일 휴식 제한 초과 · 11:22/ })).toHaveAttribute(
      "href",
      "/admin/attendance/students/s1?cohort=c8&date=2026-12-23&history=00000000-0000-7000-8000-0000000000aa",
    );
    expect(within(panel).getByText("30초 안에 결과가 기록되지 않음")).toBeInTheDocument();
    expect(within(panel).getByText("1일 휴식 제한 초과 히스토리에서 만듦")).toBeInTheDocument();

    await user.click(within(panel).getByRole("button", { name: "전달됨" }));
    await waitFor(() => expect(reviews).toEqual([{ action: "DELIVERED" }]));
    expect(await within(panel).findByText("김관리 · 12/23 12:00")).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "다시 보내기" })).not.toBeInTheDocument();
  });

  it("휴가 DM (V16): 종류 이름·대상, 보낸 곳은 수강생 Discord DM", async () => {
    const vacation = item(D1, {
      kind: "VACATION_DM",
      channel: "DISCORD",
      notice: "VACATION_STAFF_CANCELED",
      status: "FAILED",
      error: "no_discord_id",
      day: null,
      people: ["이서연"],
      preview: "이서연 님, 신청하셨던 휴가를 아래 사유로 운영진이 직접 취소했습니다.",
      reviewable: true,
      can_resend: true,
    });
    mockApi({
      items: [vacation],
      opened: detail(vacation, {
        provider_channel_id: null,
        slack: null,
        dm_content: "## [오즈코딩스쿨 휴가 취소 안내]\n이서연 님, 신청하셨던 휴가를 운영진이 직접 취소했습니다.",
        history: null,
        transitions: [
          { at: "2026-12-23T02:22:00Z", status: "PENDING", reason: null },
          { at: "2026-12-23T02:22:01Z", status: "FAILED", reason: "no_discord_id" },
        ],
      }),
    });
    const user = userEvent.setup();
    renderRoute("/admin/attendance/deliveries?cohort=c8&tab=dm");

    const [row] = (await screen.findAllByRole("row")).slice(1);
    expect(row).toHaveTextContent("운영진 휴가 취소");
    expect(row).toHaveTextContent("이서연");
    await user.click(screen.getByRole("button", { name: /운영진 휴가 취소 12월 23일 11:22 발송 열기/ }));
    const panel = await screen.findByRole("dialog");
    expect(await within(panel).findByText("수강생 Discord DM")).toBeInTheDocument();
    expect(within(panel).getByText("대상")).toBeInTheDocument();
    expect(within(panel).getByRole("article", { name: "DM 운영진 휴가 취소" })).toHaveTextContent(
      "운영진이 직접 취소했습니다.",
    );
  });

  it("관리 권한이 없으면 확인 처리 버튼 없이 닫기만", async () => {
    mockApi({ access: READER });
    const user = userEvent.setup();
    renderRoute(`/admin/attendance/deliveries?cohort=c8&delivery=${D1}`);

    const panel = await screen.findByRole("dialog");
    expect(await within(panel).findByText("작업이 멈춰 전달 여부를 모름")).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "전달됨" })).not.toBeInTheDocument();
    await user.click(within(panel).getAllByRole("button", { name: "닫기" }).at(-1)!);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("빈 목록과 오류", async () => {
    mockApi({ items: [] });
    renderRoute("/admin/attendance/deliveries?cohort=c8");
    expect(await screen.findByText("보낸 Slack 알림이 없어요")).toBeInTheDocument();
  });

  it("목록을 불러오지 못하면 다시 시도", async () => {
    mockApi({ fail: true });
    renderRoute("/admin/attendance/deliveries?cohort=c8");
    expect(await screen.findByRole("button", { name: /다시 시도/ })).toBeInTheDocument();
  });
});
