/**
 * 달력 날짜 색 (사용자 요청): 토요일은 파랑, 일요일·공휴일은 빨강. 모든 달력이 이 규칙을 쓴다.
 * 날짜 키는 KST 'YYYY-MM-DD' 문자열이다.
 */
export const SATURDAY_TEXT = "text-info-text";
export const SUNDAY_TEXT = "text-destructive-text";

/** 'YYYY-MM-DD'의 요일: 0(일) ~ 6(토) */
export function dayOfWeek(key: string): number {
  const [y, m, d] = key.split("-").map(Number);
  return new Date(Date.UTC(y!, m! - 1, d!)).getUTCDay();
}

/** 날짜 숫자 글자색. 평일이면 null (각 달력의 기본색) */
export function dayTone(key: string, holiday = false): string | null {
  const dow = dayOfWeek(key);
  if (holiday || dow === 0) return SUNDAY_TEXT;
  return dow === 6 ? SATURDAY_TEXT : null;
}

/** 요일 머리 글자색 (0=일 ~ 6=토). 평일이면 null */
export function weekdayTone(dow: number): string | null {
  return dow === 0 ? SUNDAY_TEXT : dow === 6 ? SATURDAY_TEXT : null;
}
