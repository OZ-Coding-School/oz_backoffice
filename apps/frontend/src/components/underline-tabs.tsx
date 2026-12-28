import type { ReactNode } from "react";

import { type UnderlineTabSize, UNDERLINE_TAB_LIST, underlineTabClass } from "@/lib/underline-tab";
import { cn } from "@/lib/utils";

/**
 * 화면 안 탭 전환의 공용 모양: 밑줄 탭 (decisions F173).
 * 아래 테두리 줄 위에 탭을 두고, 고른 탭은 보라 글자 + 보라 밑줄 2px, 나머지는 회색 글자.
 * 주소가 바뀌는 탭은 `nav > ul` 안의 라우터 `Link`에 `underlineTabClass`를,
 * 화면 안에서만 바뀌는 탭은 `UnderlineTabList` + `UnderlineTab`을 쓴다.
 */
export function UnderlineTabList({
  label,
  className,
  children,
}: {
  label: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div role="tablist" aria-label={label} className={cn(UNDERLINE_TAB_LIST, className)}>
      {children}
    </div>
  );
}

export function UnderlineTab({
  active,
  onClick,
  size = "md",
  className,
  children,
}: {
  active: boolean;
  onClick: () => void;
  size?: UnderlineTabSize;
  className?: string;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={cn(underlineTabClass(active, size), className)}
    >
      {children}
    </button>
  );
}
