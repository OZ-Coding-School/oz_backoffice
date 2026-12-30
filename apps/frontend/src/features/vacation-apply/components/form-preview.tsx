import { PenLine } from "lucide-react";

import {
  fitSize,
  formRows,
  type FormPreviewValues,
  formLayout,
  PAGE_HEIGHT,
  PAGE_WIDTH,
  REASON_ROW,
  ROW,
  SIGNER_SPACING,
  TITLE_SPACING,
  wrapText,
} from "../form-layout";

/**
 * 휴가신청서 미리보기 (Figma `신청하기 ④`, V19 ⑥·V20 ①). 서버 PDF와 같은 A4 배치를 SVG로 그리고,
 * '(인)' 자리에만 서명 영역을 겹친다. 종이는 테마와 관계없이 흰 바탕·검은 글자.
 */
export function FormPreview({ values, onSign }: { values: FormPreviewValues; onSign: () => void }) {
  const layout = formLayout(values.form.name);
  const { left, right, labelWidth } = layout;
  const tableWidth = right - left;
  const valueX = left + labelWidth;
  const valueCenter = valueX + (tableWidth - labelWidth) / 2;
  const reason = values.reason.trim() || values.form.default_reason;
  let reasonSize = 12;
  let reasonLines = wrapText(reason, reasonSize, tableWidth - labelWidth - 16);
  while (reasonLines.length * reasonSize * 1.3 > REASON_ROW - 8 && reasonSize > 8) {
    reasonSize -= 0.5;
    reasonLines = wrapText(reason, reasonSize, tableWidth - labelWidth - 16);
  }
  const leading = reasonSize * 1.3;
  const reasonCenterY = layout.reasonTop + REASON_ROW / 2;
  const [wy, wm, wd] = values.form.written_on.split("-").map(Number);
  const pct = (n: number, total: number) => `${(n / total) * 100}%`;
  const { seal, signature } = layout;

  return (
    <div className="relative mx-auto w-full max-w-xl bg-white text-black shadow-md">
      <svg
        viewBox={`0 0 ${PAGE_WIDTH} ${PAGE_HEIGHT}`}
        className="block h-auto w-full font-sans"
        role="img"
        aria-label="휴가신청서 미리보기"
        fill="currentColor"
      >
        <text x={left} y={layout.headerY} fontSize={11}>
          ■ 넥스트러너스 - 휴가신청서
        </text>
        <text
          x={PAGE_WIDTH / 2 + TITLE_SPACING / 2}
          y={layout.titleY}
          fontSize={20}
          fontWeight={700}
          textAnchor="middle"
          letterSpacing={TITLE_SPACING}
        >
          휴가신청서
        </text>
        <g stroke="currentColor" strokeWidth={1.5} fill="none">
          <rect x={left} y={layout.tableTop} width={tableWidth} height={layout.tableHeight} />
          {layout.rowsTop.map((top) => (
            <g key={top}>
              <line x1={left} y1={top + ROW} x2={right} y2={top + ROW} />
              <line x1={valueX} y1={top} x2={valueX} y2={top + ROW} />
            </g>
          ))}
          <line x1={left} y1={layout.reasonTop + REASON_ROW} x2={right} y2={layout.reasonTop + REASON_ROW} />
          <line x1={valueX} y1={layout.reasonTop} x2={valueX} y2={layout.reasonTop + REASON_ROW} />
        </g>
        {formRows(values).map(([label, value], i) => {
          const top = layout.rowsTop[i] ?? 0;
          const size = fitSize(value, 12, tableWidth - labelWidth - 16);
          return (
            <g key={label}>
              <text x={left + labelWidth / 2} y={top + ROW / 2 + 4} fontSize={12} textAnchor="middle">
                {label}
              </text>
              <text x={valueCenter} y={top + ROW / 2 + size / 3} fontSize={size} textAnchor="middle">
                {value}
              </text>
            </g>
          );
        })}
        <text x={left + labelWidth / 2} y={reasonCenterY + 4} fontSize={12} textAnchor="middle">
          신청 사유
        </text>
        {reasonLines.map((line, i) => (
          <text
            key={`${i}-${line}`}
            x={valueCenter}
            y={reasonCenterY - ((reasonLines.length - 1) * leading) / 2 + reasonSize / 3 + i * leading}
            fontSize={reasonSize}
            textAnchor="middle"
          >
            {line}
          </text>
        ))}
        <text x={PAGE_WIDTH / 2} y={layout.bodyY} fontSize={12} textAnchor="middle">
          위와 같이 휴가를 신청하오니 승인하여 주시기 바랍니다.
        </text>
        <text x={PAGE_WIDTH / 2} y={layout.dateY} fontSize={12} textAnchor="middle" xmlSpace="preserve">
          {`${wy}년   ${wm}월   ${wd}일`}
        </text>
        <text x={layout.signerX} y={layout.signerY} fontSize={12} letterSpacing={SIGNER_SPACING} xmlSpace="preserve">
          {`신청자: ${values.form.name} (인)`}
        </text>
        {values.signature ? (
          <image
            href={values.signature}
            x={signature.x}
            y={signature.y}
            width={signature.width}
            height={signature.height}
            preserveAspectRatio="xMidYMid meet"
          />
        ) : null}
      </svg>
      <button
        type="button"
        onClick={onSign}
        aria-label={values.signature ? "다시 서명" : "눌러서 서명"}
        className="group absolute rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
        style={{
          left: pct(seal.x - 3, PAGE_WIDTH),
          top: pct(seal.y - 3, PAGE_HEIGHT),
          width: pct(seal.width + 6, PAGE_WIDTH),
          height: pct(seal.height + 6, PAGE_HEIGHT),
        }}
      >
        {values.signature ? null : (
          <>
            <span
              aria-hidden
              className="absolute inset-0 rounded-sm border border-dashed border-primary bg-primary/15"
            />
            <span
              aria-hidden
              className="absolute right-0 bottom-full mb-1 inline-flex items-center gap-1 rounded-full bg-primary px-2 py-0.5 text-caption whitespace-nowrap text-primary-foreground shadow-sm"
            >
              <PenLine className="size-3" />
              눌러서 서명
            </span>
          </>
        )}
      </button>
    </div>
  );
}
