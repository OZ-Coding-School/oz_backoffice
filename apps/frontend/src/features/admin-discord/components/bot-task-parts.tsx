import { Badge } from "@/components/ui/badge";

import {
  EXECUTION_STATUS_LABELS,
  EXECUTION_STATUS_VARIANT,
  KIND_LABELS,
  KIND_VARIANT,
  TARGET_STATUS_LABELS,
  type ExecutionStatus,
  type TargetStatus,
  type TaskKind,
} from "../bot-tasks";

/** 작업 종류 배지: 역할부여 파랑 · 예약 메시지 보라 · 수료생 서버 노랑 */
export function KindBadge({ kind }: { kind: TaskKind }) {
  return <Badge variant={KIND_VARIANT[kind]}>{KIND_LABELS[kind]}</Badge>;
}

/** 실행 상태 (F97 진한 상태 배지) */
export function ExecutionBadge({ status }: { status: ExecutionStatus }) {
  return <Badge variant={EXECUTION_STATUS_VARIANT[status]}>{EXECUTION_STATUS_LABELS[status]}</Badge>;
}

const TARGET_VARIANT = { WAITING: "secondary", IN_PROGRESS: "success", ENDED: "outline" } as const;

/** 대상 기수의 작업 상태: 대기 · 진행 중 · 종료 */
export function TargetStatusBadge({ status }: { status: TargetStatus }) {
  return <Badge variant={TARGET_VARIANT[status]}>{TARGET_STATUS_LABELS[status]}</Badge>;
}
