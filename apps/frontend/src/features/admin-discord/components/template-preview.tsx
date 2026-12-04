import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useMemo, useState, type ReactNode } from "react";

import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { errorText } from "@/features/admin-org/text";
import { staffAccessQuery } from "@/features/staff/api";
import { CohortChooser } from "@/features/staff/components/cohort-picker";
import { formatKst } from "@/lib/datetime";
import { useDebounced } from "@/lib/use-debounced";

import { previewNeeds } from "../body-helpers";
import {
  messagePreviewQuery,
  messageVariablesQuery,
  VARIABLE_INPUT_LABELS,
  type MessagePreviewRequest,
  type TemplateScope,
  type UserVariable,
} from "../message-templates";
import { DiscordMessage } from "./discord-message";

const BODY_LIMIT = 2000;

/**
 * 본문 미리보기 (F122·G27): 본문 섹션에서 [미리보기]로 바꾸면 보인다. 미리볼 기수 · 발송 시점 · 사용자 변수 값으로
 * 서버가 치환한 본문을 디스코드 메시지 모양으로 보여 준다. 변수 값은 처음엔 기본값.
 * 봇 작업(F126)은 `cohortIds`로 대상 기수만 고르게 하고, 값은 처음엔 작업·기수에 저장된 값을 쓴다.
 */
export function TemplatePreview({
  scope,
  bootcampId,
  cohortId,
  body,
  variables,
  cohortIds,
  taskValues,
  targetValues,
  defaultAt,
}: {
  scope: TemplateScope;
  bootcampId: string | null;
  cohortId: string | null;
  body: string;
  variables: UserVariable[];
  /** 이 기수들만 고르게 한다 (봇 작업의 대상 기수). 비었으면 범위로 거른다 */
  cohortIds?: string[];
  /** 저장된 작업 공통 값 (봇 작업) */
  taskValues?: Record<string, string> | null;
  /** 저장된 기수별 값 (봇 작업, 기수 ID → 값) */
  targetValues?: Record<string, Record<string, string> | null>;
  /** 처음 발송 시점 (봇 작업은 다음 실행). 없으면 지금 */
  defaultAt?: string | null;
}) {
  const access = useQuery(staffAccessQuery);
  const system = useQuery(messageVariablesQuery);
  // 본문이 쓰는 변수에 따라 고를 것만 보인다 (기수·발송 시점)
  const needs = previewNeeds(body, system.data?.variables, variables);
  // 템플릿 범위 안의 기수만 (기수 템플릿은 그 기수 하나)
  const cohorts = (access.data?.cohorts ?? []).filter((c) =>
    cohortIds?.length
      ? cohortIds.includes(c.id)
      : scope === "COHORT"
        ? c.id === cohortId
        : scope === "BOOTCAMP"
          ? c.bootcamp_id === bootcampId
          : true,
  );
  const [picked, setPicked] = useState<string | null>(null);
  const cohort = cohorts.find((c) => c.id === picked) ?? cohorts[0];
  const [now] = useState(() => new Date());
  const [date, setDate] = useState(() => formatKst(defaultAt ?? now, "yyyy-MM-dd"));
  const [time, setTime] = useState(() => formatKst(defaultAt ?? now, "HH:mm"));
  const [values, setValues] = useState<Record<string, string>>({});
  const saved = (v: UserVariable) =>
    v.input === "COHORT" ? (cohort ? targetValues?.[cohort.id]?.[v.name] : undefined) : taskValues?.[v.name];
  const valueOf = (v: UserVariable) => values[v.name] ?? saved(v) ?? v.default ?? "";
  const stored = taskValues !== undefined || targetValues !== undefined;

  const request: MessagePreviewRequest = {
    body,
    variables,
    values: Object.fromEntries(
      variables.filter((v) => (v.input ?? "TASK") === "TASK" && valueOf(v)).map((v) => [v.name, valueOf(v)]),
    ),
    target_values: Object.fromEntries(
      variables.filter((v) => v.input === "COHORT" && valueOf(v)).map((v) => [v.name, valueOf(v)]),
    ),
    // 서버는 기수가 있어야 본문을 바꿔 준다: 고르는 칸을 숨겨도 첫 기수로 보낸다
    cohort_id: cohort?.id ?? null,
    at: date && time ? `${date}T${time}:00+09:00` : null,
  };
  // 입력이 멈추면 보낸다 (본문을 고칠 때마다 보내지 않게)
  const key = useDebounced(JSON.stringify(request), 400);
  const debounced = useMemo(() => JSON.parse(key) as MessagePreviewRequest, [key]);
  const preview = useQuery({
    ...messagePreviewQuery(debounced),
    enabled: !!debounced.body.trim() && (!needs.cohort || !!debounced.cohort_id),
    placeholderData: keepPreviousData,
  });
  const result = preview.data;

  return (
    <div className="flex flex-col gap-3">
      {needs.cohort || needs.sendTime || variables.length ? (
        <div role="group" aria-label="미리보기 조건" className="flex flex-col gap-3 rounded-lg bg-muted/50 p-4">
          <ul className="flex flex-col gap-2.5">
            {needs.cohort ? (
              <ConditionRow label="미리볼 기수">
                {cohorts.length ? (
                  <CohortChooser
                    variant="field"
                    label="미리볼 기수"
                    remember={false}
                    cohorts={cohorts}
                    value={cohort?.id}
                    onPick={(c) => setPicked(c?.id ?? null)}
                    className="w-full"
                  />
                ) : (
                  <span className="text-body text-muted-foreground">볼 수 있는 기수가 없어요</span>
                )}
              </ConditionRow>
            ) : null}
            {needs.sendTime ? (
              <ConditionRow label="발송 시점">
                <span className="flex gap-2">
                  <Input
                    type="date"
                    aria-label="발송 날짜"
                    value={date}
                    onChange={(e) => setDate(e.target.value)}
                    className="min-w-0 flex-1"
                  />
                  <Input
                    type="time"
                    aria-label="발송 시각"
                    value={time}
                    onChange={(e) => setTime(e.target.value)}
                    className="w-32"
                  />
                </span>
              </ConditionRow>
            ) : null}
            {variables.map((v) => (
              <ConditionRow
                key={v.name}
                label={`{${v.name}}`}
                badge={
                  <Badge variant={v.input === "COHORT" ? "info" : "secondary"}>
                    {VARIABLE_INPUT_LABELS[v.input ?? "TASK"]}
                  </Badge>
                }
              >
                <ValueInput
                  variable={v}
                  value={valueOf(v)}
                  onChange={(value) => setValues({ ...values, [v.name]: value })}
                />
              </ConditionRow>
            ))}
          </ul>
          <p className="text-caption text-muted-foreground">
            {variables.length
              ? stored
                ? "변수 값은 처음엔 작업·기수에 저장된 값(없으면 기본값)이에요. 여기서 바꾼 값은 미리보기에만 써요."
                : "변수 값은 처음엔 기본값이에요. 여기서 바꾼 값은 미리보기에만 쓰고 저장하지 않아요."
              : needs.cohort && needs.sendTime
                ? "기수와 발송 시점을 바꾸면 {기수}·{발송일} 같은 변수가 그 값으로 바뀌어요."
                : needs.cohort
                  ? "기수를 바꾸면 {기수} 같은 변수가 그 기수 값으로 바뀌어요."
                  : "발송 시점을 바꾸면 {발송일} 같은 변수가 그 날짜로 바뀌어요."}
          </p>
        </div>
      ) : null}

      {!body.trim() ? (
        <p className="text-body text-muted-foreground">본문을 입력하면 디스코드 메시지 모양으로 보여 줘요.</p>
      ) : needs.cohort && !cohort ? (
        <p className="text-body text-muted-foreground">미리볼 기수가 있어야 변수를 바꿔 보여 줄 수 있어요.</p>
      ) : preview.isError ? (
        <Alert variant="error" title={errorText(preview.error)} />
      ) : !result ? (
        <div className="flex justify-center py-6">
          <Spinner />
        </div>
      ) : (
        <>
          {result.errors.length ? (
            <Alert
              variant="error"
              title="본문이나 변수에 고칠 곳이 있어요"
              description={<List items={result.errors} />}
            />
          ) : null}
          {result.body !== null || !needs.cohort ? (
            <DiscordMessage
              // 볼 수 있는 기수가 없으면 서버가 바꾸지 않는다: 기수가 필요 없는 본문은 그대로 보여 준다
              body={result.body ?? debounced.body}
              at={debounced.at ?? now}
              userNames={result.mentions?.user_names ?? {}}
              now={now}
            />
          ) : null}
          <div className="flex items-start justify-between gap-3 text-caption text-muted-foreground">
            <span>역할·채널 멘션은 보낼 때 그 서버에서 이름으로 찾아요. 없으면 글자로 나가요.</span>
            <span className="flex shrink-0 items-center gap-2 tabular-nums">
              {result.too_long ? <Badge variant="destructive">2,000자 초과</Badge> : null}
              {(result.length ?? 0).toLocaleString()} / {BODY_LIMIT.toLocaleString()}자
            </span>
          </div>
          {result.missing.length ? (
            <Alert
              variant="warning"
              title="값이 없는 변수가 있어요"
              description={`${result.missing.map((n) => `{${n}}`).join(", ")} — 값이 없어 변수 이름 그대로 보여요. 위에서 값을 넣으면 그 값으로 보여요.`}
            />
          ) : null}
          {result.warnings.length ? (
            <Alert variant="warning" title="확인할 것" description={<List items={result.warnings} />} />
          ) : null}
        </>
      )}
    </div>
  );
}

/** 미리보기 조건 한 줄: 같은 폭의 이름 칸 | 같은 폭의 입력 칸 */
function ConditionRow({ label, badge, children }: { label: string; badge?: ReactNode; children: ReactNode }) {
  return (
    <li className="grid grid-cols-[180px_minmax(0,384px)] items-center gap-4">
      <span className="flex min-w-0 items-center gap-1.5">
        <span className="truncate text-body text-muted-foreground">{label}</span>
        {badge}
      </span>
      {children}
    </li>
  );
}

function List({ items }: { items: string[] }) {
  return (
    <ul className="list-disc pl-4">
      {items.map((t) => (
        <li key={t}>{t}</li>
      ))}
    </ul>
  );
}

export function ValueInput({
  variable: v,
  value,
  onChange,
}: {
  variable: UserVariable;
  value: string;
  onChange: (value: string) => void;
}) {
  const label = `${v.name} 값`;
  if (v.type === "SELECT") {
    return (
      <Select value={value || undefined} onValueChange={onChange}>
        <SelectTrigger aria-label={label} className="w-full">
          <SelectValue placeholder="고르세요" />
        </SelectTrigger>
        <SelectContent>
          {(v.options ?? []).map((o) => (
            <SelectItem key={o} value={o}>
              {o}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    );
  }
  return (
    <Input
      aria-label={label}
      type={v.type === "DATE" ? "date" : v.type === "NUMBER" ? "number" : v.type === "URL" ? "url" : "text"}
      value={value}
      placeholder={v.type === "URL" ? "https://" : "값 없음"}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}
