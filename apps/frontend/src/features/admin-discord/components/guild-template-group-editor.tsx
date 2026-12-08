import { ListOrdered, Plus, Trash2 } from "lucide-react";
import { useId, useState } from "react";

import { PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { HelpTip } from "@/components/ui/help-tip";
import { Input } from "@/components/ui/input";

import {
  GROUP_PREFIX_LIMIT,
  MAX_GROUPS,
  MAX_ROLE_KINDS,
  numberedValues,
  ROLE_KIND_LIMIT,
  VALUE_LIMIT,
} from "../guild-template-draft";
import { useTemplateEditing } from "../guild-template-wizard";
import {
  DEFAULT_PREFIX,
  GROUP_VALUE_SUFFIX,
  groupRoleName,
  groupVariable,
  type GroupKind,
  type TemplateGroup,
} from "../guild-templates";

const SHOWN_GROUPS = 3;
const NEW_STYLE = { color: null, hoist: false, mentionable: false, permissions: [] };

/**
 * 위저드 그룹 정보 단계 (F143·F144): 예시 그룹 목록(직접 입력 + [숫자로 채우기])·역할 구분(선택)·역할 이름 앞말,
 * 넣은 값으로 그룹 변수와 만들어질 역할 이름을 바로 보여 준다(실제 생성 아님).
 */
export function GroupStep() {
  const id = useId();
  const { content, setContent } = useTemplateEditing();
  const group = content.group;
  const label = groupVariable(content);
  const [filling, setFilling] = useState(false);
  if (!group || !label || !content.kind || content.kind === "BASIC") return null;
  const kind: GroupKind = content.kind;
  const values = group.example_values ?? [];
  const kinds = group.role_kinds ?? [];
  const prefix = group.prefix ?? "";
  const update = (patch: Partial<TemplateGroup>) => setContent((c) => ({ ...c, group: { ...group, ...patch } }));
  const setValues = (next: string[]) => update({ example_values: next });
  const setKinds = (next: typeof kinds) => update({ role_kinds: next });

  const shown = values.map((v) => v.trim()).filter(Boolean);
  const total = shown.length * (1 + kinds.length);

  return (
    <div className="flex flex-col gap-4">
      <PanelSection
        title={`예시 ${label} 목록 ${values.length}/${MAX_GROUPS}`}
        actions={
          <HelpTip label="예시 그룹 목록">
            {`미리보기에 쓰는 예시예요. 실제 ${label} 목록은 기수에 적용할 때 넣어요.`}
          </HelpTip>
        }
      >
        <ol aria-label={`예시 ${label} 목록`} className="flex flex-col gap-2">
          {values.map((value, i) => (
            <li key={i} className="flex items-center gap-2">
              <span className="w-6 shrink-0 text-right text-caption text-muted-foreground tabular-nums">{i + 1}</span>
              <Input
                aria-label={`예시 ${label} ${i + 1}번째 값`}
                value={value}
                maxLength={VALUE_LIMIT}
                placeholder={label}
                onChange={(e) => setValues(values.map((x, j) => (j === i ? e.target.value : x)))}
                className="w-72"
              />
              <Button
                type="button"
                variant="ghost"
                size="sm"
                aria-label={`${i + 1}번째 값 빼기`}
                onClick={() => setValues(values.filter((_, j) => j !== i))}
              >
                <Trash2 />
              </Button>
            </li>
          ))}
        </ol>
        <div className="flex flex-wrap gap-2">
          {values.length < MAX_GROUPS ? (
            <Button type="button" variant="outline" size="sm" onClick={() => setValues([...values, ""])}>
              <Plus />값 추가
            </Button>
          ) : null}
          <Button type="button" variant="outline" size="sm" onClick={() => setFilling(true)}>
            <ListOrdered />
            숫자로 채우기
          </Button>
        </div>
      </PanelSection>

      <PanelSection
        title={`역할 구분 ${kinds.length}/${MAX_ROLE_KINDS} (선택)`}
        actions={
          <HelpTip label="역할 구분">
            그룹 역할 하나 외에 역할 구분마다 역할을 하나씩 더 만들어요. 예: 강사·리더·팀원·멘토. 없으면 그룹마다 역할
            하나만 만들어요.
          </HelpTip>
        }
      >
        {kinds.length ? (
          <ol aria-label="역할 구분" className="flex flex-col gap-2">
            {kinds.map((k, i) => (
              <li key={i} className="flex items-center gap-2">
                <span className="w-6 shrink-0 text-right text-caption text-muted-foreground tabular-nums">{i + 1}</span>
                <Input
                  aria-label={`역할 구분 ${i + 1}번째`}
                  value={k.name}
                  maxLength={ROLE_KIND_LIMIT}
                  placeholder="예: 리더"
                  onChange={(e) => setKinds(kinds.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))}
                  className="w-72"
                />
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  aria-label={`역할 구분 ${k.name.trim() || `${i + 1}번째`} 빼기`}
                  onClick={() => setKinds(kinds.filter((_, j) => j !== i))}
                >
                  <Trash2 />
                </Button>
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-body text-muted-foreground">역할 구분이 없어요. 그룹마다 역할 하나만 만들어요.</p>
        )}
        {kinds.length < MAX_ROLE_KINDS ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="self-start"
            onClick={() => setKinds([...kinds, { name: "", ...NEW_STYLE }])}
          >
            <Plus />
            역할 구분 추가
          </Button>
        ) : null}
      </PanelSection>

      <PanelSection title="역할 이름">
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${id}-prefix`} className="text-body-strong text-foreground">
            앞말
          </label>
          <Input
            id={`${id}-prefix`}
            value={prefix}
            maxLength={GROUP_PREFIX_LIMIT}
            placeholder={DEFAULT_PREFIX[kind] ? `기본 ${DEFAULT_PREFIX[kind]}` : "없음"}
            onChange={(e) => update({ prefix: e.target.value })}
            className="w-72"
          />
          <span className="text-caption text-muted-foreground">
            {`이름 형식은 {앞말}{${label}}, 역할 구분이 있으면 {앞말}{${label}}_{역할}로 고정이에요. 앞말만 고칠 수 있어요.`}
          </span>
        </div>
      </PanelSection>

      <PanelSection title="만들어질 역할">
        <div className="flex flex-wrap items-center gap-2 text-caption text-muted-foreground">
          <span>반복 생성 변수</span>
          <Badge variant="info">{`{${label}}`}</Badge>
          <span>— 카테고리·채널 이름에 넣으면 그룹마다 이 값으로 바뀌어요.</span>
        </div>
        {shown.length ? (
          <>
            <ul aria-label="만들어질 역할" className="flex flex-col gap-1">
              {shown.slice(0, SHOWN_GROUPS).map((v) => (
                <li key={v} className="text-body text-foreground">
                  {[
                    groupRoleName(prefix, v),
                    ...kinds.map((k) => groupRoleName(prefix, v, k.name.trim() || "역할")),
                  ].join(", ")}
                </li>
              ))}
            </ul>
            <p className="text-caption text-muted-foreground">
              {`${shown.length > SHOWN_GROUPS ? "… " : ""}예시 값으로 총 ${total}개. 실제로는 적용할 때 넣은 목록으로 만들어요.`}
            </p>
          </>
        ) : (
          <p className="text-body text-muted-foreground">{`예시 ${label}을 넣으면 만들어질 역할 이름을 보여 줘요.`}</p>
        )}
      </PanelSection>

      {filling ? (
        <NumberFillDialog
          label={label}
          suffix={GROUP_VALUE_SUFFIX[kind]}
          replacing={values.some((v) => v.trim())}
          onCancel={() => setFilling(false)}
          onFill={(next) => {
            setValues(next);
            setFilling(false);
          }}
        />
      ) : null}
    </div>
  );
}

/** [숫자로 채우기] (F143): 시작 ~ 끝 번호와 앞뒤 글자로 목록을 채우고 하나씩 고친다 */
export function NumberFillDialog({
  label,
  suffix,
  replacing,
  onCancel,
  onFill,
}: {
  label: string;
  suffix: string;
  /** 이미 값이 있으면 바꾼다고 알린다 */
  replacing: boolean;
  onCancel: () => void;
  onFill: (values: string[]) => void;
}) {
  const id = useId();
  const [start, setStart] = useState("1");
  const [end, setEnd] = useState("5");
  const [before, setBefore] = useState("");
  const [after, setAfter] = useState(suffix);
  const s = Number.parseInt(start, 10);
  const e = Number.parseInt(end, 10);
  const values = numberedValues(s, e, before.trim(), after.trim());
  const problem =
    Number.isNaN(s) || Number.isNaN(e) || s < 0 || s > e
      ? "시작 번호가 끝 번호보다 크지 않게 넣으세요."
      : values.length > MAX_GROUPS
        ? `한 번에 ${MAX_GROUPS}개까지예요.`
        : values.some((v) => v.length > VALUE_LIMIT)
          ? `값은 ${VALUE_LIMIT}자까지예요.`
          : null;
  const field = (key: string, text: string, value: string, set: (v: string) => void, numeric = false) => (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={`${id}-${key}`} className="text-body-strong text-foreground">
        {text}
      </label>
      <Input
        id={`${id}-${key}`}
        value={value}
        inputMode={numeric ? "numeric" : undefined}
        maxLength={numeric ? 3 : 20}
        onChange={(ev) => set(ev.target.value)}
      />
    </div>
  );
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onCancel())}>
      <DialogContent className="flex max-w-110 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">숫자로 채우기</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {`번호에 앞뒤 글자를 붙여 ${label} 목록을 채워요. 채운 뒤 하나씩 고칠 수 있어요.`}
        </DialogDescription>
        <div className="grid grid-cols-2 gap-3">
          {field("start", "시작 번호", start, setStart, true)}
          {field("end", "끝 번호", end, setEnd, true)}
          {field("before", "앞 글자", before, setBefore)}
          {field("after", "뒤 글자", after, setAfter)}
        </div>
        <div aria-label="채울 값" className="rounded-lg bg-muted/50 px-3 py-2 text-caption">
          {problem ? (
            <span className="text-foreground">{problem}</span>
          ) : (
            <span className="text-foreground">
              {`${values.slice(0, SHOWN_GROUPS).join(", ")}${values.length > SHOWN_GROUPS ? " …" : ""} · 총 ${values.length}개`}
            </span>
          )}
        </div>
        {replacing ? <p className="text-caption text-muted-foreground">지금 목록을 이 값으로 바꿔요.</p> : null}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onCancel}>
            취소
          </Button>
          <Button type="button" disabled={!!problem} onClick={() => onFill(values)}>
            채우기
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
