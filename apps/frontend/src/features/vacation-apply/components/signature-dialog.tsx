import { useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

import { SIGNER_SPACING } from "../form-layout";
import {
  clampPlacement,
  composeSignature,
  DEFAULT_PLACEMENT,
  INK,
  LINE_WIDTH,
  MIN_SCALE,
  placedRect,
  trimmedPng,
  type Placement,
  type Size,
  type TrimmedSignature,
} from "../signature";

/** 서명 칸(pt)과 그 안의 '(인)' 글자 자리(칸 기준 pt) */
export interface SealBox extends Size {
  seal: { x: number; y: number; width: number; height: number };
}

/**
 * 서명 창 (Figma `④ 서명 창`·`서명 시트`, V19 ⑥·V22). 데스크톱·태블릿은 가운데 창, 휴대폰은 아래에서 올라오는 시트.
 * 이름을 정자로 쓰면 아래 '(인)' 칸 미리보기에서 서명을 끌어 옮기고 크기를 바꾼다.
 * [서명 완료]는 칸과 같은 비율의 PNG로 넘긴다(서버는 칸에 그대로 넣는다).
 */
export function SignatureDialog({
  open,
  onOpenChange,
  onDone,
  box,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDone: (png: string) => void;
  box: SealBox;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        showClose={false}
        className={cn(
          "inset-x-0 top-auto bottom-0 translate-y-0 rounded-t-2xl rounded-b-none p-5",
          "md:inset-x-4 md:top-1/2 md:bottom-auto md:max-w-lg md:-translate-y-1/2 md:rounded-2xl md:p-6",
        )}
      >
        {/* 창을 닫으면 내용이 사라져 다시 열 때 빈 칸으로 시작한다 */}
        <SignaturePad box={box} onCancel={() => onOpenChange(false)} onDone={onDone} />
      </DialogContent>
    </Dialog>
  );
}

function SignaturePad({
  box,
  onCancel,
  onDone,
}: {
  box: SealBox;
  onCancel: () => void;
  onDone: (png: string) => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const drawing = useRef(false);
  const [empty, setEmpty] = useState(true);
  const [trimmed, setTrimmed] = useState<TrimmedSignature | null>(null);
  const [placement, setPlacement] = useState<Placement>(DEFAULT_PLACEMENT);
  const [saving, setSaving] = useState(false);

  // 처음 누를 때 칸 크기에 맞춰 캔버스를 준비한다 (선명하게 기기 픽셀 비율만큼).
  // 창이 열리는 애니메이션 중에 준비하면 크기가 어긋나거나 그린 선이 지워지므로 미리 하지 않는다.
  const ready = useRef(false);
  const prepare = (canvas: HTMLCanvasElement) => {
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    if (!ready.current) {
      const ratio = window.devicePixelRatio || 1;
      canvas.width = Math.max(1, Math.round(canvas.offsetWidth * ratio));
      canvas.height = Math.max(1, Math.round(canvas.offsetHeight * ratio));
      ctx.scale(ratio, ratio);
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.lineWidth = LINE_WIDTH;
      ctx.strokeStyle = INK;
      ready.current = true;
    }
    return ctx;
  };

  // 화면 좌표 → 캔버스 좌표 (창 애니메이션의 확대·축소와 관계없이 칸 크기 기준)
  const point = (e: PointerEvent<HTMLCanvasElement>) => {
    const canvas = e.currentTarget;
    const rect = canvas.getBoundingClientRect();
    const sx = rect.width ? canvas.offsetWidth / rect.width : 1;
    const sy = rect.height ? canvas.offsetHeight / rect.height : 1;
    return { x: (e.clientX - rect.left) * sx, y: (e.clientY - rect.top) * sy };
  };
  const down = (e: PointerEvent<HTMLCanvasElement>) => {
    const ctx = prepare(e.currentTarget);
    if (!ctx) return;
    e.currentTarget.setPointerCapture?.(e.pointerId);
    drawing.current = true;
    const { x, y } = point(e);
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(x + 0.01, y + 0.01);
    ctx.stroke();
    setEmpty(false);
  };
  const move = (e: PointerEvent<HTMLCanvasElement>) => {
    if (!drawing.current) return;
    const ctx = e.currentTarget.getContext("2d");
    if (!ctx) return;
    const { x, y } = point(e);
    ctx.lineTo(x, y);
    ctx.stroke();
  };
  const up = () => {
    if (!drawing.current) return;
    drawing.current = false;
    // 획을 마칠 때마다 '(인)' 칸 미리보기를 고친다 (자리는 칸 안에 남게 다시 맞춘다)
    const canvas = canvasRef.current;
    const next = canvas ? trimmedPng(canvas) : null;
    setTrimmed(next);
    if (next) setPlacement((p) => clampPlacement(next, box, p));
  };
  const clear = () => {
    const canvas = canvasRef.current;
    canvas?.getContext("2d")?.clearRect(0, 0, canvas.width, canvas.height);
    setEmpty(true);
    setTrimmed(null);
    setPlacement(DEFAULT_PLACEMENT);
  };
  const done = async () => {
    if (!trimmed) return;
    setSaving(true);
    try {
      const image = new Image();
      image.src = trimmed.url;
      await image.decode();
      onDone(composeSignature(image, box, placement));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1.5">
        <DialogTitle className="text-h3 text-foreground">서명</DialogTitle>
        <DialogDescription className="text-body-sm text-muted-foreground">
          칸 안에 이름을 정자로 또박또박 써 주세요. 사인(서명 모양)은 받지 않아요.
        </DialogDescription>
      </div>
      <canvas
        ref={canvasRef}
        aria-label="서명 칸"
        className="h-40 w-full touch-none rounded-lg border border-border bg-white"
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={up}
        onPointerLeave={up}
        onPointerCancel={up}
      />
      {trimmed ? <PlacementEditor box={box} image={trimmed} placement={placement} onChange={setPlacement} /> : null}
      <div className="flex items-center gap-2">
        <Button variant="ghost" size="sm" onClick={clear} disabled={empty}>
          지우기
        </Button>
        <div className="ml-auto flex gap-2">
          <Button variant="outline" size="sm" onClick={onCancel}>
            취소
          </Button>
          <Button size="sm" onClick={() => void done()} disabled={empty || !trimmed || saving}>
            서명 완료
          </Button>
        </div>
      </div>
    </div>
  );
}

const STEP = 0.04;

/** '(인)' 칸을 크게 보여 주고 서명을 끌어 옮기고(화살표 키도) 크기를 바꾼다 (V22) */
function PlacementEditor({
  box,
  image,
  placement,
  onChange,
}: {
  box: SealBox;
  image: TrimmedSignature;
  placement: Placement;
  onChange: (p: Placement) => void;
}) {
  const drag = useRef<{ x: number; y: number; start: Placement } | null>(null);
  const rect = placedRect(image, box, placement);
  const set = (p: Placement) => onChange(clampPlacement(image, box, p));

  const down = (e: PointerEvent<SVGSVGElement>) => {
    e.currentTarget.setPointerCapture?.(e.pointerId);
    drag.current = { x: e.clientX, y: e.clientY, start: placement };
  };
  const move = (e: PointerEvent<SVGSVGElement>) => {
    const start = drag.current;
    if (!start) return;
    const { width, height } = e.currentTarget.getBoundingClientRect();
    if (!width || !height) return;
    set({
      ...start.start,
      cx: start.start.cx + (e.clientX - start.x) / width,
      cy: start.start.cy + (e.clientY - start.y) / height,
    });
  };
  const up = () => {
    drag.current = null;
  };
  const key = (e: KeyboardEvent<SVGSVGElement>) => {
    const delta: Record<string, [number, number]> = {
      ArrowLeft: [-STEP, 0],
      ArrowRight: [STEP, 0],
      ArrowUp: [0, -STEP],
      ArrowDown: [0, STEP],
    };
    const d = delta[e.key];
    if (!d) return;
    e.preventDefault();
    set({ ...placement, cx: placement.cx + d[0], cy: placement.cy + d[1] });
  };

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-baseline justify-between gap-2">
        <p className="text-label text-foreground">신청서에 들어갈 자리</p>
        <p className="text-caption text-muted-foreground">끌어서 옮기고 크기를 바꿀 수 있어요.</p>
      </div>
      <svg
        role="group"
        aria-label="서명 위치 (화살표 키로 옮기기)"
        tabIndex={0}
        viewBox={`0 0 ${box.width} ${box.height}`}
        className="mx-auto w-full max-w-64 cursor-move touch-none rounded-md border border-dashed border-primary bg-white text-black outline-none focus-visible:ring-2 focus-visible:ring-ring"
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={up}
        onKeyDown={key}
      >
        <text
          x={box.seal.x}
          y={box.seal.y + box.seal.height - 4}
          fontSize={12}
          letterSpacing={SIGNER_SPACING}
          fill="currentColor"
          opacity={0.35}
        >
          (인)
        </text>
        <image
          href={image.url}
          x={rect.x}
          y={rect.y}
          width={rect.width}
          height={rect.height}
          preserveAspectRatio="none"
        />
      </svg>
      <label className="flex items-center gap-3 text-body-sm text-muted-foreground">
        크기
        <input
          type="range"
          min={MIN_SCALE}
          max={1}
          step={0.05}
          value={placement.scale}
          onChange={(e) => set({ ...placement, scale: Number(e.target.value) })}
          className="flex-1 accent-primary"
        />
        <span className="w-10 text-right tabular-nums">{Math.round(placement.scale * 100)}%</span>
      </label>
    </div>
  );
}
