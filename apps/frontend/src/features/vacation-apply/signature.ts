/** 서명 이미지 도우미 (V19 ⑥) */
export const INK = "#000000"; // 신청서(PDF)에 들어가는 서명은 테마와 관계없이 검은색
export const LINE_WIDTH = 3;
const PADDING = 8;
const MAX_EXPORT = 1200;

/** 그린 부분만 잘라 PNG data URL로 (빈 칸이면 null) */
export function trimmedPng(canvas: HTMLCanvasElement): string | null {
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
