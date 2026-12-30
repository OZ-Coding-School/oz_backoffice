/** 기간 확인·신청 오류 코드 → 문구 (V20 ③). 휴가 모자람은 날짜·개수가 든 서버 문구를 쓴다 */
export const VACATION_ERROR_MESSAGES: Record<string, string> = {
  vacation_overlap: "고른 기간에 이미 신청한 휴가가 있어요. 다른 날짜를 골라 주세요.",
  vacation_no_training_day: "고른 기간에 훈련일이 없어요.",
  vacation_start_too_early: "휴가 시작일은 어제부터 고를 수 있어요.",
  vacation_after_cohort_end: "휴가는 기수 종료일까지만 신청할 수 있어요.",
  vacation_range_invalid: "휴가 시작일은 종료일보다 늦을 수 없어요.",
  vacation_not_enrolled: "수강 중인 기수에서만 휴가를 신청할 수 있어요.",
  vacation_reason_too_long: "휴가 사유는 200자까지 쓸 수 있어요.",
  vacation_signature_invalid: "서명을 다시 넣어 주세요.",
  vacation_signature_too_large: "서명을 다시 넣어 주세요.",
};

/** 서버 문구를 그대로 쓰는 코드 */
export const SERVER_MESSAGE_CODES = new Set(["vacation_not_earned"]);

export const VACATION_FALLBACK_MESSAGE = "잠시 후 다시 시도해 주세요.";

export function vacationErrorMessage(code: string, serverMessage: string): string {
  if (SERVER_MESSAGE_CODES.has(code) && serverMessage) return serverMessage;
  return VACATION_ERROR_MESSAGES[code] ?? VACATION_FALLBACK_MESSAGE;
}
