import { cn } from "@/lib/utils";

/** 밑줄 탭 클래스 (decisions F173). 부품은 `components/underline-tabs.tsx`. */
export type UnderlineTabSize = "md" | "sm";

export const UNDERLINE_TAB_LIST = "flex gap-1 border-b border-border";

export function underlineTabClass(active: boolean, size: UnderlineTabSize = "md"): string {
  return cn(
    "-mb-px inline-flex items-center gap-1.5 border-b-2 px-3 outline-none focus-visible:ring-2 focus-visible:ring-ring",
    size === "md" ? "h-10 text-body" : "h-8 text-label",
    active ? "border-primary text-primary-text" : "border-transparent text-muted-foreground hover:text-foreground",
  );
}
