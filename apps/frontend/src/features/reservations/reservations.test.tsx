import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import { makeRequest, mockBalances, mockRequestList } from "@/features/requests/test-utils";
import { makeSession, mockSessionDetail } from "@/features/sessions/test-utils";
import { apiUrl, errorBody } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

const brief = (status: "SCHEDULED" | "COMPLETED", recorded = false) => ({
  id: "s1",
  starts_at: "2026-11-24T10:00:00Z",
  ends_at: "2026-11-24T11:00:00Z",
  status,
  recorded,
});

const UPCOMING = makeRequest({
  id: "r2",
  status: "APPROVED",
  topic: "포트폴리오 리뷰",
  session: brief("SCHEDULED"),
  balance: { state: "USED", minutes: 60 },
});
const PAST = makeRequest({
  id: "r4",
  status: "APPROVED",
  topic: "README 구성",
  session: { ...brief("COMPLETED", true), id: "s2" },
  balance: { state: "USED", minutes: 60 },
});
const CANCELED = makeRequest({
  id: "r3",
  status: "CANCELED",
  topic: "이력서 첨삭",
  cancel_reason: "일정이 바뀌었어요",
  canceled_at: "2026-11-06T03:30:00Z",
  canceled_by: "REQUESTER",
  balance: { state: "RETURNED", minutes: 60 },
});

beforeEach(() => {
  resetAuth();
  mockSignedIn(makeMe());
  mockBalances();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("내 예약 목록 (F103·A119)", () => {
  it("다가오는 탭이 기본이고 탭마다 건수, 확정 예약은 세션 상태로 보여 준다", async () => {
    const seen = mockRequestList([makeRequest(), UPCOMING, PAST, CANCELED]);
    const user = userEvent.setup();
    await renderRoute("/mentoring/reservations");

    const tabs = await screen.findByRole("navigation", { name: "예약 보기" });
    expect(within(tabs).getByRole("link", { name: "다가오는 1" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: "승인 대기 1" })).toBeInTheDocument();
    expect(within(tabs).getByRole("link", { name: "지난 멘토링 1" })).toBeInTheDocument();
    expect(within(tabs).getByRole("link", { name: "취소·반려 1" })).toBeInTheDocument();
    const card = await screen.findByRole("link", { name: "포트폴리오 리뷰 · 예정" });
    expect(card).toHaveAttribute("href", "/mentoring/reservations/r2");
    expect(within(card).getByText("11/24(화) 19:00 ~ 20:00")).toBeInTheDocument();
    expect(seen.at(-1)?.view).toBe("upcoming");

    await user.click(within(tabs).getByRole("link", { name: "지난 멘토링 1" }));
    expect(await screen.findByRole("link", { name: "README 구성 · 완료" })).toBeInTheDocument();
    expect(seen.at(-1)?.view).toBe("past");

    await user.click(within(tabs).getByRole("link", { name: "취소·반려 1" }));
    expect(await screen.findByText("취소 사유 · 일정이 바뀌었어요 (11/06 12:30 본인 취소)")).toBeInTheDocument();
  }, 20_000);

  it("고른 탭에 예약이 없으면 그 탭의 안내를 보여 준다", async () => {
    mockRequestList([makeRequest()]);
    await renderRoute("/mentoring/reservations");
    expect(await screen.findByRole("heading", { name: "다가오는 멘토링이 없어요" })).toBeInTheDocument();
  });

  it("목록 끝이 보이면 다음 20개를 이어 붙인다", async () => {
    const observers: ((entries: { isIntersecting: boolean }[]) => void)[] = [];
    vi.stubGlobal(
      "IntersectionObserver",
      class {
        constructor(cb: (entries: { isIntersecting: boolean }[]) => void) {
          observers.push(cb);
        }
        observe() {}
        disconnect() {}
      },
    );
    const many = Array.from({ length: 25 }, (_, i) => makeRequest({ id: `r${i}`, topic: `질문 ${i + 1}` }));
    const seen = mockRequestList(many);
    await renderRoute("/mentoring/reservations?tab=pending");
    expect(await screen.findByRole("link", { name: "질문 20 · 승인 대기" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "질문 21 · 승인 대기" })).not.toBeInTheDocument();
    observers.at(-1)?.([{ isIntersecting: true }]);
    expect(await screen.findByRole("link", { name: "질문 25 · 승인 대기" })).toBeInTheDocument();
    expect(new Set(seen.map((s) => s.offset))).toEqual(new Set([0, 20]));
  });

  it("불러오지 못하면 다시 시도할 수 있다", async () => {
    server.use(
      http.get(apiUrl("/api/v1/me/mentoring/requests"), () => HttpResponse.json(errorBody("x"), { status: 500 })),
    );
    await renderRoute("/mentoring/reservations");
    expect(await screen.findByRole("button", { name: "다시 시도" })).toBeInTheDocument();
  });

  it("멘토는 들어올 수 없다", async () => {
    mockRequestList([]);
    mockSignedIn(makeMe({ account_type: "MENTOR", name: "김멘토", is_super_admin: false }));
    const { router } = await renderRoute("/mentoring/reservations");
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
  });
});

describe("예전 주소 (F103)", () => {
  it("신청 내역·진행 기록 주소는 내 예약으로 넘긴다", async () => {
    mockRequestList([makeRequest()]);
    const { router } = await renderRoute("/mentoring/requests?tab=pending");
    await waitFor(() => expect(router.state.location.pathname).toBe("/mentoring/reservations"));
    expect(router.state.location.search).toEqual({ tab: "pending" });
  });

  it("세션 상세 주소는 그 예약 상세로 넘긴다", async () => {
    mockSessionDetail(makeSession());
    server.use(http.get(apiUrl("/api/v1/mentoring/requests/{request_id}"), () => HttpResponse.json(UPCOMING)));
    const { router } = await renderRoute("/mentoring/sessions/s1");
    await waitFor(() => expect(router.state.location.pathname).toBe("/mentoring/reservations/r1"));
  });
});
