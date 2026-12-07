import type { UseQueryResult } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Hash, Lock, Users, Volume2 } from "lucide-react";
import { useId, useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { errorText } from "@/features/admin-org/text";
import type { StaffCohort } from "@/features/staff/api";
import { cn } from "@/lib/utils";

import { OVERWRITE_LABELS } from "../api";
import {
  channelOverwrites,
  cohortLabel,
  exampleSummary,
  expansionProblems,
  isPrivateChannel,
  overwriteName,
  rolesWhoSee,
  type ExpandedChannel,
  type Expansion,
  type PreviewExample,
  type RepeatExample,
} from "../guild-template-preview";
import type { GuildTemplateContent } from "../guild-templates";
import { RoleDot } from "./guild-template-parts";

const NO_COHORT = "__none";
const NO_COHORT_LABEL = "기수 없이 (OZ · 오즈 과정 · 1기)";

/**
 * 위저드 미리보기 단계 (F140): 예시 값으로 펼친 서버 모습을 디스코드 3단으로 —
 * 왼쪽 채널 트리 · 가운데 고른 채널(볼 수 있는 역할) · 오른쪽 역할 목록. 위에는 예시 값 요약 + [예시 값 바꾸기].
 */
export function TemplatePreview({
  content,
  example,
  cohorts,
  onExample,
  query,
}: {
  content: GuildTemplateContent;
  /** 지금 구성에 맞춘 예시 값 */
  example: PreviewExample;
  cohorts: StaffCohort[];
  onExample: (next: PreviewExample) => void;
  query: UseQueryResult<Expansion>;
}) {
  const [editing, setEditing] = useState(false);
  const picked = cohorts.find((c) => c.id === example.cohortId);
  const summary = exampleSummary(example, content, picked ? cohortLabel(picked) : NO_COHORT_LABEL);
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center gap-3 border-b border-border px-6 py-3">
        <span className="text-caption text-muted-foreground">예시</span>
        <span aria-label="예시 값" className="min-w-0 flex-1 truncate text-body text-foreground" title={summary}>
          {summary}
        </span>
        <Button type="button" variant="outline" size="sm" onClick={() => setEditing(true)}>
          예시 값 바꾸기
        </Button>
      </div>
      {query.isPending ? (
        <p className="p-6 text-body text-muted-foreground">예시 값으로 펼치는 중이에요…</p>
      ) : query.isError ? (
        <div className="p-6">
          <Alert
            variant="error"
            title="이 예시 값으로는 서버를 만들 수 없어요"
            description={
              <div className="flex flex-col gap-2">
                <ul aria-label="펼친 결과 문제" className="list-disc pl-4">
                  {expansionProblems(query.error, errorText).map((p) => (
                    <li key={p}>{p}</li>
                  ))}
                </ul>
                <span>[예시 값 바꾸기]로 값을 바꾸거나 앞 단계에서 고쳐요. 문제가 있으면 저장할 수 없어요.</span>
              </div>
            }
          />
        </div>
      ) : (
        <ServerView expansion={query.data} />
      )}
      {editing ? (
        <ExampleDialog
          content={content}
          example={example}
          cohorts={cohorts}
          onCancel={() => setEditing(false)}
          onApply={(next) => {
            onExample(next);
            setEditing(false);
          }}
        />
      ) : null}
    </div>
  );
}

function ServerView({ expansion }: { expansion: Expansion }) {
  const loose = expansion.channels.filter((c) => c.category_id === null);
  const first = loose[0] ?? expansion.channels[0];
  const [selectedId, setSelectedId] = useState<string | undefined>(first?.id);
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const selected = expansion.channels.find((c) => c.id === selectedId) ?? first;
  const rows = selected ? channelOverwrites(expansion, selected) : [];
  const see = selected ? rolesWhoSee(expansion, rows) : null;
  const shownRoles = see ? expansion.roles.filter((r) => see.has(r.id)) : expansion.roles;

  const channelButton = (ch: ExpandedChannel) => {
    const Icon = ch.type === "VOICE" ? Volume2 : Hash;
    const active = ch.id === selected?.id;
    return (
      <li key={ch.id}>
        <button
          type="button"
          aria-current={active ? "true" : undefined}
          onClick={() => setSelectedId(ch.id)}
          className={cn(
            "flex h-8 w-full items-center gap-1.5 rounded-md px-2 text-left text-body text-discord-muted outline-none hover:bg-discord-hover hover:text-discord-text focus-visible:ring-2 focus-visible:ring-ring",
            active && "bg-discord-hover text-discord-header",
          )}
        >
          <Icon aria-hidden className="size-4 shrink-0" />
          <span className="min-w-0 flex-1 truncate">{ch.name}</span>
          {isPrivateChannel(channelOverwrites(expansion, ch)) ? (
            <Lock aria-label="비공개" className="size-3.5 shrink-0" />
          ) : null}
        </button>
      </li>
    );
  };

  return (
    <div className="flex min-h-0 flex-1">
      <nav
        aria-label="미리보기 채널"
        className="flex w-60 shrink-0 flex-col gap-2 overflow-y-auto bg-discord-code-bg p-2"
      >
        {loose.length ? <ul className="flex flex-col gap-0.5">{loose.map(channelButton)}</ul> : null}
        {expansion.categories.map((k) => {
          const open = !closed.has(k.id);
          const channels = expansion.channels.filter((c) => c.category_id === k.id);
          return (
            <div key={k.id} className="flex flex-col gap-0.5">
              <button
                type="button"
                aria-expanded={open}
                onClick={() =>
                  setClosed((old) => {
                    const next = new Set(old);
                    if (next.has(k.id)) next.delete(k.id);
                    else next.add(k.id);
                    return next;
                  })
                }
                className="flex items-center gap-1 px-1 pt-2 text-left text-caption font-semibold tracking-wide text-discord-muted uppercase outline-none hover:text-discord-text focus-visible:ring-2 focus-visible:ring-ring"
              >
                {open ? (
                  <ChevronDown aria-hidden className="size-3" />
                ) : (
                  <ChevronRight aria-hidden className="size-3" />
                )}
                <span className="min-w-0 flex-1 truncate">{k.name}</span>
                {isPrivateChannel(k.overwrites) ? <Lock aria-label="비공개" className="size-3 shrink-0" /> : null}
              </button>
              {open ? <ul className="flex flex-col gap-0.5">{channels.map(channelButton)}</ul> : null}
            </div>
          );
        })}
        {expansion.channels.length === 0 && expansion.categories.length === 0 ? (
          <p className="p-2 text-caption text-discord-muted">카테고리·채널이 없어요.</p>
        ) : null}
      </nav>

      <section aria-label="고른 채널" className="min-w-0 flex-1 overflow-y-auto bg-discord-bg p-5 text-discord-text">
        {selected ? (
          <div className="flex flex-col gap-4">
            <div className="flex flex-col gap-1.5">
              <h3 className="flex items-center gap-1.5 text-h3 text-discord-header">
                {selected.type === "VOICE" ? (
                  <Volume2 aria-hidden className="size-5 text-discord-muted" />
                ) : (
                  <Hash aria-hidden className="size-5 text-discord-muted" />
                )}
                <span className="min-w-0 truncate">{selected.name}</span>
              </h3>
              {selected.topic ? <p className="text-body text-discord-muted">{selected.topic}</p> : null}
              <div className="flex flex-wrap gap-1.5">
                <Badge variant={isPrivateChannel(rows) ? "secondary" : "outline"}>
                  {isPrivateChannel(rows) ? "비공개" : "모든 멤버 공개"}
                </Badge>
                {selected.repeat_label ? <Badge variant="info">{`여러 개 · ${selected.repeat_label}`}</Badge> : null}
                {selected.sync_permissions && selected.category_id ? (
                  <Badge variant="outline">카테고리 권한을 따라요</Badge>
                ) : null}
              </div>
            </div>
            <div className="flex flex-col gap-2">
              <h4 className="text-body-strong text-discord-header">역할별 권한</h4>
              {rows.length ? (
                <ul aria-label="역할별 권한" className="flex flex-col gap-1">
                  {rows.map((o) => {
                    const name = overwriteName(expansion, o);
                    return (
                      <li
                        key={`${o.kind}:${o.ref}`}
                        aria-label={name}
                        className="flex items-center gap-2 rounded-md bg-discord-code-bg px-3 py-2 text-body"
                      >
                        <span className="min-w-0 flex-1 truncate">{name}</span>
                        {o.kind === "NAME" ? <Badge variant="outline">서버 역할</Badge> : null}
                        <span className="text-caption text-discord-muted">
                          {`보기 ${OVERWRITE_LABELS[o.view_channel]} · 보내기 ${OVERWRITE_LABELS[o.send_messages]}`}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="text-body text-discord-muted">따로 정한 권한이 없어요. 서버 기본 권한을 따라요.</p>
              )}
            </div>
          </div>
        ) : (
          <p className="text-body text-discord-muted">채널이 없어요.</p>
        )}
      </section>

      <aside
        aria-label="미리보기 역할"
        className="flex w-56 shrink-0 flex-col gap-2 overflow-y-auto bg-discord-code-bg p-3"
      >
        <h4 className="text-caption font-semibold tracking-wide text-discord-muted uppercase">
          {see ? `볼 수 있는 역할 — ${shownRoles.length}` : `역할 — ${shownRoles.length}`}
        </h4>
        {see && !shownRoles.length ? (
          <p className="text-caption text-discord-muted">이 채널을 볼 수 있는 템플릿 역할이 없어요.</p>
        ) : null}
        <ul aria-label="역할 목록" className="flex flex-col gap-0.5">
          {shownRoles.map((r) => (
            <li
              key={r.id}
              aria-label={r.name}
              className="flex h-8 items-center gap-2 rounded-md px-2 text-body text-discord-text"
            >
              <RoleDot color={r.color ?? null} />
              <span className="min-w-0 flex-1 truncate">{r.name}</span>
              {r.repeat_label ? <span className="text-caption text-discord-muted">여러 개</span> : null}
            </li>
          ))}
        </ul>
        <div className="mt-1 flex h-8 items-center gap-2 border-t border-discord-divider px-2 pt-1 text-body text-discord-muted">
          <Users aria-hidden className="size-4" />
          <span className="flex-1">@everyone</span>
          <span className="text-caption">
            {expansion.everyone_permissions === null ? "그대로" : `권한 ${expansion.everyone_permissions.length}개`}
          </span>
        </div>
      </aside>
    </div>
  );
}

/** [예시 값 바꾸기] 창 (F140): 예시 기수 · 물어볼 값 · 숫자 범위 시작 ~ 끝 · 값 목록(줄마다 하나) */
function ExampleDialog({
  content,
  example,
  cohorts,
  onCancel,
  onApply,
}: {
  content: GuildTemplateContent;
  example: PreviewExample;
  cohorts: StaffCohort[];
  onCancel: () => void;
  onApply: (next: PreviewExample) => void;
}) {
  const id = useId();
  const [cohortId, setCohortId] = useState(example.cohortId);
  const [variables, setVariables] = useState(example.variables);
  // 입력 중에는 글자로 두고 [펼쳐 보기]에서 숫자·줄로 바꾼다
  const [repeats, setRepeats] = useState<Record<string, { start: string; end: string } | { values: string }>>(() =>
    Object.fromEntries(
      Object.entries(example.repeats).map(([k, r]) => [
        k,
        "start" in r ? { start: String(r.start), end: String(r.end) } : { values: r.values.join("\n") },
      ]),
    ),
  );
  const apply = () => {
    const next: Record<string, RepeatExample> = {};
    for (const [k, r] of Object.entries(repeats)) {
      next[k] =
        "start" in r
          ? { start: Number.parseInt(r.start, 10) || 0, end: Number.parseInt(r.end, 10) || 0 }
          : {
              values: r.values
                .split("\n")
                .map((v) => v.trim())
                .filter(Boolean),
            };
    }
    onApply({ cohortId, variables, repeats: next });
  };
  const sets = content.repeat_sets ?? [];
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onCancel())}>
      <DialogContent className="flex max-h-[85vh] max-w-120 flex-col gap-4 overflow-y-auto p-6">
        <DialogTitle className="text-h2 text-foreground">예시 값 바꾸기</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          미리보기에만 쓰고 템플릿에는 저장하지 않아요. 적용할 때는 기수와 값을 다시 정해요.
        </DialogDescription>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${id}-cohort`} className="text-body-strong text-foreground">
            예시 기수
          </label>
          <Select value={cohortId ?? NO_COHORT} onValueChange={(v) => setCohortId(v === NO_COHORT ? null : v)}>
            <SelectTrigger id={`${id}-cohort`} className="font-normal">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={NO_COHORT}>{NO_COHORT_LABEL}</SelectItem>
              {cohorts.map((c) => (
                <SelectItem key={c.id} value={c.id}>
                  {cohortLabel(c)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        {Object.keys(variables).length ? (
          <div className="flex flex-col gap-2">
            <span className="text-body-strong text-foreground">적용할 때 물어볼 값</span>
            {Object.entries(variables).map(([name, value], i) => (
              <div key={name} className="grid grid-cols-[120px_minmax(0,1fr)] items-center gap-3">
                <label htmlFor={`${id}-v-${i}`} className="truncate text-body text-muted-foreground">
                  {name}
                </label>
                <Input
                  id={`${id}-v-${i}`}
                  value={value}
                  maxLength={100}
                  onChange={(e) => setVariables({ ...variables, [name]: e.target.value })}
                />
              </div>
            ))}
          </div>
        ) : null}
        {sets.length ? (
          <div className="flex flex-col gap-2">
            <span className="text-body-strong text-foreground">반복 생성 변수</span>
            {sets.map((s) => {
              const r = repeats[s.key];
              if (!r) return null;
              return "start" in r ? (
                <div key={s.key} className="grid grid-cols-[120px_minmax(0,1fr)] items-center gap-3">
                  <span className="truncate text-body text-muted-foreground">{s.label}</span>
                  <span className="flex items-center gap-2">
                    <Input
                      aria-label={`${s.label} 시작 번호`}
                      inputMode="numeric"
                      value={r.start}
                      onChange={(e) => setRepeats({ ...repeats, [s.key]: { ...r, start: e.target.value } })}
                      className="w-20"
                    />
                    ~
                    <Input
                      aria-label={`${s.label} 끝 번호`}
                      inputMode="numeric"
                      value={r.end}
                      onChange={(e) => setRepeats({ ...repeats, [s.key]: { ...r, end: e.target.value } })}
                      className="w-20"
                    />
                  </span>
                </div>
              ) : (
                <div key={s.key} className="grid grid-cols-[120px_minmax(0,1fr)] items-start gap-3">
                  <label htmlFor={`${id}-r-${s.key}`} className="truncate pt-2 text-body text-muted-foreground">
                    {s.label}
                  </label>
                  <Textarea
                    id={`${id}-r-${s.key}`}
                    rows={3}
                    value={r.values}
                    placeholder="줄마다 값 하나"
                    onChange={(e) => setRepeats({ ...repeats, [s.key]: { values: e.target.value } })}
                    className="font-normal"
                  />
                </div>
              );
            })}
          </div>
        ) : null}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onCancel}>
            취소
          </Button>
          <Button type="button" onClick={apply}>
            펼쳐 보기
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
