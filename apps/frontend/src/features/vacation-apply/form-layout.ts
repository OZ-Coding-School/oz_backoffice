import type { VacationFormValues } from "./api";

/**
 * 휴가신청서 미리보기 배치 (V19 ⑥·V20 ①⑤). 백엔드 PDF(`integrations/pdf/vacation_form.py`)와 같은 A4 좌표를
 * 화면 좌표(위에서 아래로)로 옮긴다. 글자 폭은 Noto Sans KR 글자 폭 표로 어림한다(미리보기용).
 */
export const PAGE_WIDTH = 595.28;
export const PAGE_HEIGHT = 841.89;

const CM = 72 / 2.54;
const MARGIN = 2.54 * CM;
const ROW = 30;
const REASON_ROW = 80;
const SIGN_HEIGHT = 36;
const SIGN_LIFT = 9;
const SIGN_GAP = 2;
export const TITLE_SPACING = 0.3 * CM;
export const SIGNER_SPACING = 3;

/** Noto Sans KR Regular의 글자 폭 (1em 기준) */
function advance(char: string): number {
  if (/[가-힣ㄱ-ㅎㅏ-ㅣ]/.test(char)) return 0.92;
  if (char === " ") return 0.224;
  if (char === "(" || char === ")") return 0.338;
  if (char === "." || char === ":" || char === ",") return 0.278;
  if (/[0-9~]/.test(char)) return 0.555;
  if (char === "-") return 0.347;
  if (/[A-Z]/.test(char)) return 0.62;
  if (/[a-z]/.test(char)) return 0.55;
  return 1;
}

export function textWidth(text: string, size: number, spacing = 0): number {
  const chars = [...text];
  return chars.reduce((sum, c) => sum + advance(c) * size, 0) + spacing * Math.max(0, chars.length - 1);
}

/** 폭에 맞게 글자 크기를 줄인다 (최소 8pt, PDF `_fit`) */
export function fitSize(text: string, size: number, width: number): number {
  let s = size;
  while (s > 8 && textWidth(text, s) > width) s -= 0.5;
  return s;
}

/** 폭에 맞춰 줄을 나눈다 (공백 기준, 긴 낱말은 글자 단위) */
export function wrapText(text: string, size: number, width: number): string[] {
  const lines: string[] = [];
  for (const paragraph of text.split("\n")) {
    let line = "";
    for (const word of paragraph.split(" ")) {
      const candidate = line ? `${line} ${word}` : word;
      if (textWidth(candidate, size) <= width) {
        line = candidate;
        continue;
      }
      if (line) lines.push(line);
      line = "";
      for (const char of word) {
        if (textWidth(line + char, size) > width && line) {
          lines.push(line);
          line = "";
        }
        line += char;
      }
    }
    lines.push(line);
  }
  return lines;
}

export interface FormLayout {
  left: number;
  right: number;
  labelWidth: number;
  headerY: number;
  titleY: number;
  tableTop: number;
  tableHeight: number;
  rowsTop: number[];
  reasonTop: number;
  bodyY: number;
  dateY: number;
  signerY: number;
  signerX: number;
  /** '(인)' 글자 자리 */
  seal: { x: number; y: number; width: number; height: number };
  /** 서명 이미지 칸 (이름 끝 ~ 표 테두리) */
  signature: { x: number; y: number; width: number; height: number };
}

/** PDF와 같은 배치를 화면 좌표(위 → 아래)로 */
export function formLayout(name: string, rowCount = 5): FormLayout {
  const left = MARGIN;
  const right = PAGE_WIDTH - MARGIN;
  const tableWidth = right - left;
  const description = 80 + 3.096 * CM + 80 + 16 + 80 + 44;
  const tableHeight = ROW * rowCount + REASON_ROW + description;
  const block = 11 + 11 + 28 + 22 + tableHeight;
  const top = PAGE_HEIGHT - (PAGE_HEIGHT - block) / 2;
  const flip = (y: number) => PAGE_HEIGHT - y;

  const tableTopPdf = top - block + tableHeight;
  const rowsTop = Array.from({ length: rowCount }, (_, i) => flip(tableTopPdf - ROW * i));
  let y = tableTopPdf - ROW * rowCount;
  const reasonTop = flip(y);
  y -= REASON_ROW;
  y -= 80;
  const bodyY = flip(y - 12);
  y -= 3.096 * CM + 80;
  const dateY = flip(y - 12);
  y -= 16 + 80;
  const signerYPdf = y - 14 - 12;

  const signerText = `신청자: ${name} (인)`;
  const signerX = right - 20 - textWidth(signerText, 12, SIGNER_SPACING);
  const nameEnd = signerX + textWidth(`신청자: ${name}`, 12, SIGNER_SPACING);
  const sealWidth = textWidth("(인)", 12, SIGNER_SPACING);
  const centerY = signerYPdf + 4 + SIGN_LIFT;

  return {
    left,
    right,
    labelWidth: tableWidth / 4,
    headerY: flip(top - 11),
    titleY: flip(top - 11 - 11 - 20),
    tableTop: flip(tableTopPdf),
    tableHeight,
    rowsTop,
    reasonTop,
    bodyY,
    dateY,
    signerY: flip(signerYPdf),
    signerX,
    seal: { x: right - 20 - sealWidth, y: flip(signerYPdf + 12), width: sealWidth, height: 16 },
    signature: {
      x: nameEnd + SIGN_GAP,
      y: flip(centerY + SIGN_HEIGHT / 2),
      width: right - SIGN_GAP - (nameEnd + SIGN_GAP),
      height: SIGN_HEIGHT,
    },
  };
}

export { ROW, REASON_ROW };

export interface FormPreviewValues {
  form: VacationFormValues;
  start: string;
  end: string;
  dayCount: number;
  reason: string;
  signature: string | null;
}

function dot(key: string): string {
  return key.replaceAll("-", ".");
}

function birth(key: string | null): string {
  return key ? key.slice(2).replaceAll("-", ".") : "";
}

/** 표 값 (PDF `form_rows`와 같음) */
export function formRows(v: FormPreviewValues): [string, string][] {
  return [
    ["성명", v.form.name],
    ["생년월일", birth(v.form.birth_date)],
    ["훈련과정", v.form.course_name],
    ["차수", `${v.form.cohort_number} 차수`],
    ["휴가 신청일", `${dot(v.start)} ~ ${dot(v.end)}(${v.dayCount}일)`],
  ];
}
