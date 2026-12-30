import { useEffect, useRef, useState, type PointerEvent } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

import { INK, LINE_WIDTH, trimmedPng } from "../signature";

/**
 * 서명 창 (Figma `④ 서명 창`·`서명 시트`, V19 ⑥). 데스크톱·태블릿은 가운데 창, 휴대폰은 아래에서 올라오는 시트.
 * 이름을 정자로 쓰게 안내한다. [서명 완료]는 그린 부분만 잘라 넘긴다.
 */
export function SignatureDialog({
  open,
  onOpenChange,
  onDone,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDone: (png: string) => void;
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
        <SignaturePad onCancel={() => onOpenChange(false)} onDone={onDone} />
      </DialogContent>
    </Dialog>
  );
}

function SignaturePad({ onCancel, onDone }: { onCancel: () => void; onDone: (png: string) => void }) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const drawing = useRef(false);
  const [empty, setEmpty] = useState(true);

  // 칸 크기에 맞춰 캔버스를 만든다 (선명하게 기기 픽셀 비율만큼)
  useEffect(() => {
    const id = requestAnimationFrame(() => {
      const canvas = canvasRef.current;
      if (!canvas) return;
      const ratio = window.devicePixelRatio || 1;
      const rect = canvas.getBoundingClientRect();
      canvas.width = Math.max(1, Math.round(rect.width * ratio));
      canvas.height = Math.max(1, Math.round(rect.height * ratio));
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.scale(ratio, ratio);
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.lineWidth = LINE_WIDTH;
      ctx.strokeStyle = INK;
    });
    return () => cancelAnimationFrame(id);
  }, []);

  const point = (e: PointerEvent<HTMLCanvasElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  };
  const down = (e: PointerEvent<HTMLCanvasElement>) => {
    const ctx = e.currentTarget.getContext("2d");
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
    drawing.current = false;
  };
  const clear = () => {
    const canvas = canvasRef.current;
    canvas?.getContext("2d")?.clearRect(0, 0, canvas.width, canvas.height);
    setEmpty(true);
  };
  const done = () => {
    const canvas = canvasRef.current;
    const png = canvas ? trimmedPng(canvas) : null;
    if (png) onDone(png);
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
      <div className="flex items-center gap-2">
        <Button variant="ghost" size="sm" onClick={clear} disabled={empty}>
          지우기
        </Button>
        <div className="ml-auto flex gap-2">
          <Button variant="outline" size="sm" onClick={onCancel}>
            취소
          </Button>
          <Button size="sm" onClick={done} disabled={empty}>
            서명 완료
          </Button>
        </div>
      </div>
    </div>
  );
}
