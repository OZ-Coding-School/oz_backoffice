/** 휴가 신청 4단계 (V19 ②) */
export const STEPS = [
  { value: "kind", label: "종류 선택" },
  { value: "dates", label: "날짜 선택" },
  { value: "reason", label: "사유 입력" },
  { value: "confirm", label: "확인 및 서명" },
] as const;

export type FormStep = (typeof STEPS)[number]["value"];
export type VacationStep = FormStep | "done";

export const REASON_MAX = 200;
