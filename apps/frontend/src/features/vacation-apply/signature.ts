/** 서명 이미지 도우미 (V19 ⑥) */
export const INK = "#000000"; // 신청서(PDF)에 들어가는 서명은 테마와 관계없이 검은색
export const LINE_WIDTH = 3;
const PADDING = 8;
const MAX_EXPORT = 1200;

export interface Size {
  width: number;
  height: number;
}

export interface TrimmedSignature extends Size {
  url: string;
}

/** 그린 부분만 잘라 PNG data URL로 (빈 칸이면 null) */
export function trimmedPng(canvas: HTMLCanvasElement): TrimmedSignature | null {
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const { width, height } = canvas;
  const data = ctx.getImageData(0, 0, width, height).data;
  let minX = width;
  let minY = height;
  let maxX = -1;
  let maxY = -1;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      if ((data[(y * width + x) * 4 + 3] ?? 0) > 0) {
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      }
    }
  }
  if (maxX < 0) return null;
  const sx = Math.max(0, minX - PADDING);
  const sy = Math.max(0, minY - PADDING);
  const sw = Math.min(width, maxX + PADDING + 1) - sx;
  const sh = Math.min(height, maxY + PADDING + 1) - sy;
  const scale = Math.min(1, MAX_EXPORT / Math.max(sw, sh));
  const out = document.createElement("canvas");
  out.width = Math.max(1, Math.round(sw * scale));
  out.height = Math.max(1, Math.round(sh * scale));
  out.getContext("2d")?.drawImage(canvas, sx, sy, sw, sh, 0, 0, out.width, out.height);
  return { url: out.toDataURL("image/png"), width: out.width, height: out.height };
}

/**
 * '(인)' 칸 안의 서명 자리 (V22). 크기 1은 칸에 꼭 맞춘 크기(서버가 가운데 맞추던 크기),
 * 가운데는 칸 안 비율(0~1).
 */
export interface Placement {
  scale: number;
  cx: number;
  cy: number;
}

export const DEFAULT_PLACEMENT: Placement = { scale: 1, cx: 0.5, cy: 0.5 };
export const MIN_SCALE = 0.4;

/** 칸 안 서명 사각형 (칸 단위) */
export function placedRect(image: Size, box: Size, p: Placement): Size & { x: number; y: number } {
  const fit = Math.min(box.width / image.width, box.height / image.height) * p.scale;
  const width = image.width * fit;
  const height = image.height * fit;
  return { x: p.cx * box.width - width / 2, y: p.cy * box.height - height / 2, width, height };
}

/** 서명이 칸 밖으로 나가지 않게 크기·가운데를 맞춘다 */
export function clampPlacement(image: Size, box: Size, p: Placement): Placement {
  const scale = Math.min(1, Math.max(MIN_SCALE, p.scale));
  const { width, height } = placedRect(image, box, { ...p, scale });
  const halfX = width / 2 / box.width;
  const halfY = height / 2 / box.height;
  const clamp = (v: number, half: number) => Math.min(1 - half, Math.max(half, v));
  return { scale, cx: clamp(p.cx, halfX), cy: clamp(p.cy, halfY) };
}

/** 칸과 같은 비율의 PNG에 서명을 그 자리로 그린다. 서버는 이 PNG를 칸에 그대로 넣는다 (V22) */
export function composeSignature(image: CanvasImageSource & Size, box: Size, p: Placement, resolution = 8): string {
  const out = document.createElement("canvas");
  out.width = Math.round(box.width * resolution);
  out.height = Math.round(box.height * resolution);
  const rect = placedRect(image, box, p);
  out
    .getContext("2d")
    ?.drawImage(image, rect.x * resolution, rect.y * resolution, rect.width * resolution, rect.height * resolution);
  return out.toDataURL("image/png");
}

/** 서명 data URL → PNG Blob */
export function dataUrlToBlob(dataUrl: string): Blob {
  const [, base64 = ""] = dataUrl.split(",");
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return new Blob([bytes], { type: "image/png" });
}
