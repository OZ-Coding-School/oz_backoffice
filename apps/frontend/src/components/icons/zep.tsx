import { createLucideIcon } from "lucide-react";

/**
 * 출결 모듈 레일 아이콘 (T11): ZEP 말풍선을 본뜬 선 아이콘. 브랜드 로고 대신
 * lucide와 같은 규격(24 격자, stroke 2, round, currentColor)으로 그린다.
 */
export const ZepIcon = createLucideIcon("zep", [
  ["path", { d: "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z", key: "zep-bubble" }],
  ["path", { d: "M9 7h6l-6 6h6", key: "zep-z" }],
]);
