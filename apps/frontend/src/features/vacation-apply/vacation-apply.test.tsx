import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { ENROLLMENTS, makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import { apiUrl, errorBody } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { VacationSummary } from "./api";
import { calendarDays, chargedDays, pickDay, rangeLabel } from "./dates";
import { useVacationDraft } from "./draft";
import { formLayout, formRows, textWidth } from "./form-layout";
import { clampPlacement, dataUrlToBlob, DEFAULT_PLACEMENT, MIN_SCALE, placedRect } from "./signature";

const SUMMARY: VacationSummary = {
  cohort_id: "c12",
  periods: [],
  total_count: 6,
  earned_count: 3,
  used_count: 1,
  pending_count: 1,
  refund_pending_count: 0,
  remaining_count: 5,
  approved_count: 0,
  unused_count: 2,
  next_earn_date: "2027-01-01",
  selectable_days: [
    { date: "2027-01-04", state: "AVAILABLE" as const },
    { date: "2027-01-05", state: "AVAILABLE" as const },
    { date: "2027-01-06", state: "OCCUPIED" as const },
    { date: "2027-01-07", state: "NOT_EARNED" as const },
  ],
};

const FORM = {
  name: "가수강",
  birth_date: "2001-03-14",
  course_name: "(디지털 헬스케어) 헬스케어 데이터 분석가 양성과정",
  cohort_number: 8,
  written_on: "2026-12-30",
  default_reason: "개인 사정으로 인한 휴가",
};

const REQUEST = {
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

// 1×1 투명 PNG
const PNG =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==";

function mockVacations() {
  server.use(
    http.get(apiUrl("/api/v1/me/vacations/summary"), () => HttpResponse.json(SUMMARY)),
    http.get(apiUrl("/api/v1/me/vacations/form"), () => HttpResponse.json(FORM)),
    http.post(apiUrl("/api/v1/me/vacations/check"), () =>
      HttpResponse.json({ days: ["2027-01-04", "2027-01-05"], day_count: 2 }),
    ),
    http.get(apiUrl("/api/v1/me/vacations/{request_id}"), () => HttpResponse.json(REQUEST)),
  );
}

beforeEach(() => {
  sessionStorage.clear();
  useVacationDraft.setState({ owner: null, kind: null, start: null, end: null, reason: "", signature: null });
  resetAuth();
  mockSignedIn(makeMe());
  mockVacations();
});

describe("날짜·신청서 계산", () => {
  it("처음 누른 날은 시작, 다음은 종료, 시작보다 이른 날은 새 시작", () => {
    expect(pickDay({ start: null, end: null }, "2027-01-04")).toEqual({ start: "2027-01-04", end: null });
    expect(pickDay({ start: "2027-01-04", end: null }, "2027-01-05")).toEqual({
      start: "2027-01-04",
      end: "2027-01-05",
    });
    expect(pickDay({ start: "2027-01-04", end: null }, "2027-01-04")).toEqual({
      start: "2027-01-04",
      end: "2027-01-04",
    });
    expect(pickDay({ start: "2027-01-04", end: null }, "2027-01-01")).toEqual({ start: "2027-01-01", end: null });
    expect(pickDay({ start: "2027-01-04", end: "2027-01-05" }, "2027-01-07")).toEqual({
      start: "2027-01-07",
      end: null,
    });
  });

  it("휴가일수는 달력 날짜, 차감 예정은 기간 안 훈련일 수", () => {
    expect(calendarDays("2027-01-01", "2027-01-04")).toBe(4);
    expect(chargedDays(SUMMARY, "2027-01-01", "2027-01-05")).toBe(2);
    expect(rangeLabel("2026-12-30", "2026-12-31")).toBe("12/30(수) ~ 12/31(목)");
    expect(rangeLabel("2026-12-30", "2026-12-30")).toBe("12/30(수)");
  });

  it("표 값은 PDF와 같은 형식이다 (V20 ⑤)", () => {
    expect(
      formRows({ form: FORM, start: "2027-01-04", end: "2027-01-05", dayCount: 2, reason: "", signature: null }),
    ).toEqual([
      ["성명", "가수강"],
      ["생년월일", "01.03.14"],
      ["훈련과정", FORM.course_name],
      ["차수", "8 차수"],
      ["휴가 신청일", "2027.01.04 ~ 2027.01.05(2일)"],
    ]);
  });

  it("서명 칸은 이름 끝 ~ 표 테두리, (인)을 덮고 조금 위로 (V20 ⑤)", () => {
    const layout = formLayout("가수강");
    const nameEnd = layout.signerX + textWidth("신청자: 가수강", 12, 3);
    expect(layout.signature.x).toBeGreaterThan(nameEnd);
    expect(layout.signature.x + layout.signature.width).toBeLessThan(layout.right);
    expect(layout.seal.x).toBeGreaterThanOrEqual(layout.signature.x);
    expect(layout.signature.height).toBe(36);
    // 가운데가 (인) 기준선보다 위
    expect(layout.signature.y + layout.signature.height / 2).toBeLessThan(layout.signerY);
  });

  it("서명 자리: 크기 1은 칸에 꼭 맞고 가운데 (V22)", () => {
    const box = { width: 100, height: 36 };
    const rect = placedRect({ width: 200, height: 100 }, box, DEFAULT_PLACEMENT);
    expect(rect).toEqual({ x: 14, y: 0, width: 72, height: 36 });
  });

  it("서명 자리는 칸 밖으로 나가지 않고 크기는 최소~1 (V22)", () => {
    const box = { width: 100, height: 36 };
    const image = { width: 200, height: 100 };
    // 너무 오른쪽·아래로 끌면 칸 끝에 붙는다
    const moved = clampPlacement(image, box, { scale: 0.5, cx: 2, cy: 2 });
    const rect = placedRect(image, box, moved);
    expect(rect.x + rect.width).toBeCloseTo(100);
    expect(rect.y + rect.height).toBeCloseTo(36);
    // 크기 1이면 세로가 꽉 차 위아래로는 움직이지 않는다
    expect(clampPlacement(image, box, { scale: 1, cx: 0.5, cy: 0.9 }).cy).toBeCloseTo(0.5);
    expect(clampPlacement(image, box, { scale: 0.1, cx: 0.5, cy: 0.5 }).scale).toBe(MIN_SCALE);
    expect(clampPlacement(image, box, { scale: 3, cx: 0.5, cy: 0.5 }).scale).toBe(1);
  });

  it("서명 data URL을 PNG Blob으로", () => {
    const blob = dataUrlToBlob(PNG);
    expect(blob.type).toBe("image/png");
    expect(blob.size).toBeGreaterThan(0);
  });
});

describe("휴가 신청 (V19)", () => {
  it("수강 중이면 '출결' 메뉴에 신청하기가 있다", async () => {
    renderRoute("/attendance/apply");
    const nav = (await screen.findAllByRole("navigation", { name: "메뉴" }, { timeout: 5000 }))[0]!;
    expect(await within(nav).findByRole("link", { name: /신청하기/ })).toHaveAttribute("href", "/attendance/apply");
  });

  it("수강이 끝났으면 메뉴가 없고 신청할 수 없다고 안내한다", async () => {
    server.use(
      http.get(apiUrl("/api/v1/me/enrollments"), () => HttpResponse.json([{ ...ENROLLMENTS[0], status: "COMPLETED" }])),
    );
    renderRoute("/attendance/apply");
    expect(await screen.findByText("휴가를 신청할 수 없어요", {}, { timeout: 5000 })).toBeInTheDocument();
    const nav = screen.getAllByRole("navigation", { name: "메뉴" })[0]!;
    expect(within(nav).queryByRole("link", { name: /^신청하기/ })).not.toBeInTheDocument();
  });

  it("종류 → 날짜 → 사유 → 확인 단계로 가고, 고른 기간이 '선택한 날짜'에 보인다", async () => {
    const user = userEvent.setup();
    renderRoute("/attendance/apply");
    const next = async () => user.click(await screen.findByRole("button", { name: /^다음$/ }));

    expect(await screen.findByText("무엇을 신청할까요?", {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^다음$/ })).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: /휴가 신청/ }));
    expect(screen.getAllByText("1/1(금)").length).toBeGreaterThan(0);
    await next();

    expect(await screen.findByText("휴가 날짜를 골라 주세요")).toBeInTheDocument();
    // 이미 휴가가 있는 날·모자란 날은 고를 수 없다
    expect(screen.getByRole("button", { name: /1월 6일/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /1월 7일/ })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: /1월 4일/ }));
    await user.click(screen.getByRole("button", { name: /1월 5일/ }));
    const card = screen.getByRole("region", { name: "선택한 날짜" });
    expect(within(card).getByText("1/4(월) ~ 1/5(화)")).toBeInTheDocument();
    expect(within(card).getByText("2일")).toBeInTheDocument();
    expect(within(card).getByText("2개")).toBeInTheDocument();
    await next();

    const reason = await screen.findByLabelText("휴가 사유 (선택)");
    await user.type(reason, "병원 진료");
    expect(screen.getByText("5 / 200")).toBeInTheDocument();
    await next();

    expect(await screen.findByText("휴가신청서를 확인하고 서명해 주세요")).toBeInTheDocument();
    const preview = await screen.findByRole("img", { name: "휴가신청서 미리보기" });
    expect(within(preview).getByText("8 차수")).toBeInTheDocument();
    expect(within(preview).getByText("2027.01.04 ~ 2027.01.05(2일)")).toBeInTheDocument();
    expect(within(preview).getByText("병원 진료")).toBeInTheDocument();
    // 서명 전에는 신청할 수 없다
    expect(screen.getByRole("button", { name: "신청하기" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "눌러서 서명" }));
    expect(await screen.findByRole("dialog", { name: "서명" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "서명 완료" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "취소" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("[다음]에서 기간 확인이 막히면 서버 문구를 보여 주고 머문다", async () => {
    server.use(
      http.post(apiUrl("/api/v1/me/vacations/check"), () =>
        HttpResponse.json(
          errorBody("vacation_not_earned", "휴가가 모자랍니다. 1월 5일까지 쓸 수 있는 휴가는 1개입니다."),
          {
            status: 422,
          },
        ),
      ),
    );
    useVacationDraft.setState({ owner: "u1:c12", kind: "VACATION", start: "2027-01-04", end: "2027-01-05" });
    const user = userEvent.setup();
    renderRoute("/attendance/apply?step=dates");
    await user.click(await screen.findByRole("button", { name: /^다음$/ }, { timeout: 5000 }));
    expect(await screen.findByRole("alert")).toHaveTextContent("1월 5일까지 쓸 수 있는 휴가는 1개입니다.");
    expect(screen.getByText("휴가 날짜를 골라 주세요")).toBeInTheDocument();
  });

  it("서명하고 신청하면 완료 화면으로 가고 임시 값을 비운다", async () => {
    let body = "";
    server.use(
      http.post(apiUrl("/api/v1/me/vacations"), async ({ request }) => {
        // jsdom의 Blob을 undici의 multipart 파서가 읽지 못해 본문 글자로 확인한다
        body = await request.text();
        return HttpResponse.json(REQUEST, { status: 201 });
      }),
    );
    useVacationDraft.setState({
      owner: "u1:c12",
      kind: "VACATION",
      start: "2027-01-04",
      end: "2027-01-05",
      reason: "병원 진료",
      signature: PNG,
    });
    const user = userEvent.setup();
    renderRoute("/attendance/apply?step=confirm");
    expect(await screen.findByText("서명을 넣었어요.", {}, { timeout: 5000 })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "신청하기" }));

    expect(await screen.findByText("휴가를 신청했어요")).toBeInTheDocument();
    expect(screen.getByText("승인 대기")).toBeInTheDocument();
    expect(screen.getByText("12/30(수) 14:02")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "홈으로" })).toHaveAttribute("href", "/");
    expect(body).toMatch(/name="cohort_id"\r\n\r\nc12/);
    expect(body).toMatch(/name="start_date"\r\n\r\n2027-01-04/);
    expect(body).toMatch(/name="reason"\r\n\r\n병원 진료/);
    // 테스트 환경(jsdom Blob → undici FormData)에서는 파일 이름이 'blob'으로 바뀐다
    expect(body).toContain('name="signature"; filename=');
    expect(useVacationDraft.getState().start).toBeNull();
  });

  it("신청이 겹치면 문구를 보여 준다", async () => {
    server.use(
      http.post(apiUrl("/api/v1/me/vacations"), () =>
        HttpResponse.json(errorBody("vacation_overlap"), { status: 409 }),
      ),
    );
    useVacationDraft.setState({
      owner: "u1:c12",
      kind: "VACATION",
      start: "2027-01-04",
      end: "2027-01-05",
      signature: PNG,
    });
    const user = userEvent.setup();
    renderRoute("/attendance/apply?step=confirm");
    await user.click(await screen.findByRole("button", { name: "신청하기" }, { timeout: 5000 }));
    expect(await screen.findByRole("alert")).toHaveTextContent("고른 기간에 이미 신청한 휴가가 있어요.");
  });

  it("앞 단계 값이 없으면 첫 단계로 돌아간다", async () => {
    renderRoute("/attendance/apply?step=confirm");
    expect(await screen.findByText("무엇을 신청할까요?", {}, { timeout: 5000 })).toBeInTheDocument();
  });
});
