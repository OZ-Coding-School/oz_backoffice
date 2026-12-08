import { useQuery } from "@tanstack/react-query";
import { useBlocker } from "@tanstack/react-router";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { PanelHead } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { DiscardDialog } from "@/features/admin-org/components/shared";
import { errorText } from "@/features/admin-org/text";
import { staffAccessQuery } from "@/features/staff/api";

import {
  contentForSave,
  copyDraft,
  draftOf,
  draftProblems,
  EMPTY_CONTENT,
  sameDraft,
  withGroupCategory,
  type GuildTemplateDraft,
} from "../guild-template-draft";
import {
  exampleCohorts,
  exampleFor,
  expansionQuery,
  initialExample,
  type PreviewExample,
} from "../guild-template-preview";
import {
  exampleSystem,
  pruneUnused,
  stepProblems,
  stepsFor,
  TemplateEditingContext,
  TEMPLATE_STEP_LABELS,
  type TemplateStep,
} from "../guild-template-wizard";
import {
  templateErrors,
  useCreateGuildTemplate,
  useUpdateGuildTemplate,
  writableScopes,
  type GuildTemplate,
  type GuildTemplateContent,
} from "../guild-templates";
import { ChannelsEditor } from "./guild-template-channels-editor";
import { GroupStep } from "./guild-template-group-editor";
import { InfoStep } from "./guild-template-info-editor";
import { RolesEditor } from "./guild-template-roles-editor";
import { TemplatePreview } from "./guild-template-preview";
import { StepBar } from "./step-bar";

const templateOf = (search: object) => ("template" in search ? search.template : undefined);
const stepOf = (search: object) => ("step" in search ? search.step : undefined);

/**
 * 서버 템플릿 등록·수정 위저드 (F137·F138·F144): 넓은 패널 안 `?step=` 기본 정보 → (그룹형이면 그룹 정보) →
 * 역할 → 카테고리·채널 → 미리보기.
 * 추가·복제는 차례대로(주소로 앞 단계를 건너뛰면 처음 안 끝낸 단계), 수정은 단계 표시를 눌러 어느 단계로든.
 * [생성]·[저장]은 미리보기 단계에서만, 아무 데서도 쓰지 않는 사용자 변수·여러 개 만들기는 저장 때 뺀다.
 */
export function TemplateWizard({
  template,
  copy,
  bootcamp,
  step,
  onStep,
  onCancel,
  onSaved,
}: {
  template?: GuildTemplate;
  copy?: GuildTemplate;
  /** 목록에서 골라 둔 과정 (추가 때 처음 값) */
  bootcamp?: string | undefined;
  step: TemplateStep | undefined;
  onStep: (step: TemplateStep) => void;
  /** 수정 그만두기 · 추가 닫기 */
  onCancel: () => void;
  /** 저장 뒤 (추가면 만든 템플릿) */
  onSaved: (saved: GuildTemplate) => void;
}) {
  const access = useQuery(staffAccessQuery);
  const creating = !template;
  const scopes = access.data ? writableScopes(access.data) : { common: false, bootcamps: [] };
  const [initial] = useState<GuildTemplateDraft>(() => {
    if (template) return draftOf(template);
    if (copy) {
      const usable = copy.bootcamp_id === null ? scopes.common : scopes.bootcamps.some(([b]) => b === copy.bootcamp_id);
      return copyDraft(copy, usable);
    }
    const picked = scopes.bootcamps.some(([b]) => b === bootcamp) ? bootcamp : undefined;
    return { name: "", description: "", bootcampId: picked, content: EMPTY_CONTENT };
  });
  // 기본 그룹 카테고리가 없는 그룹형 템플릿은 맨 위에 채워 둔다 (F146, 저장해야 반영)
  const [draft, setDraft] = useState(() => ({ ...initial, content: withGroupCategory(initial.content) }));
  const [touched, setTouched] = useState<TemplateStep | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  // 미리보기 예시 값 (F140): 고르기 전에는 과정의 최근 기수·기본값
  const [example, setExample] = useState<PreviewExample | null>(null);
  const create = useCreateGuildTemplate();
  const update = useUpdateGuildTemplate(template?.id ?? "");
  const pending = create.isPending || update.isPending;
  const dirty = !sameDraft(draft, initial);
  const saved = useRef(false);
  const blocker = useBlocker({
    // 단계 이동(같은 패널의 ?step=)은 막지 않는다
    shouldBlockFn: ({ current, next }) =>
      dirty &&
      !pending &&
      !saved.current &&
      (next.pathname !== current.pathname ||
        templateOf(next.search) !== templateOf(current.search) ||
        !stepOf(next.search)),
    enableBeforeUnload: () => dirty && !saved.current,
    withResolver: true,
  });

  // 추가는 앞 단계를 끝내지 않았으면 그 단계부터, 수정은 고른 단계 (기본 템플릿에는 그룹 정보가 없다)
  const steps = stepsFor(draft.content);
  const asked = step && steps.includes(step) ? step : "info";
  const firstOpen = creating
    ? steps.find((s) => s !== "preview" && stepProblems(s, draft, creating).length > 0)
    : undefined;
  const current = firstOpen && steps.indexOf(firstOpen) < steps.indexOf(asked) ? firstOpen : asked;
  const index = steps.indexOf(current);
  const problems = touched === current ? stepProblems(current, draft, creating) : [];

  const setContent = (next: GuildTemplateContent | ((current: GuildTemplateContent) => GuildTemplateContent)) => {
    setErrors([]);
    setDraft((d) => ({ ...d, content: typeof next === "function" ? next(d.content) : next }));
  };
  const go = (to: TemplateStep) => {
    setTouched(null);
    setErrors([]);
    onStep(to);
  };
  const next = () => {
    if (stepProblems(current, draft, creating).length) {
      setTouched(current);
      return;
    }
    const following = steps[index + 1];
    if (following) go(following);
  };
  const save = async () => {
    const found = draftProblems(draft, creating);
    if (found.length) {
      setErrors(found);
      return;
    }
    setErrors([]);
    const body = {
      name: draft.name.trim(),
      description: draft.description.trim() || null,
      content: contentForSave(pruneUnused(draft.content)),
    };
    try {
      const result = template
        ? await update.mutateAsync(body)
        : await create.mutateAsync({ ...body, bootcamp_id: draft.bootcampId ?? null });
      saved.current = true;
      toast.success(template ? `${result.name} 템플릿을 저장했어요` : `${result.name} 템플릿을 만들었어요`);
      onSaved(result);
    } catch (e) {
      setErrors(templateErrors(e, errorText));
    }
  };

  const bootcampName =
    template?.bootcamp_name ??
    scopes.bootcamps.find(([b]) => b === draft.bootcampId)?.[1] ??
    copy?.bootcamp_name ??
    null;
  const title = template ? `${template.name} 수정` : "서버 템플릿 추가";
  const preview = current === "preview" ? contentForSave(pruneUnused(draft.content)) : null;
  const cohorts = exampleCohorts(access.data, draft.bootcampId);
  const shown = exampleFor(example ?? initialExample(access.data, draft.bootcampId), draft.content);
  const expansion = useQuery({
    ...expansionQuery(preview ?? draft.content, shown),
    enabled: preview !== null && access.isSuccess,
  });
  // 펼친 결과에 문제가 있거나 펼치는 중이면 저장하지 않는다 (F140)
  const expanded = expansion.isSuccess;
  return (
    <TemplateEditingContext.Provider
      value={{ content: draft.content, setContent, system: exampleSystem(access.data, draft.bootcampId) }}
    >
      <PanelHead
        title={title}
        description={creating ? (copy ? `${copy.name}에서 복제` : "새 서버 템플릿") : "서버 템플릿 수정"}
        onClose={onCancel}
      />
      <StepBar
        labels={steps.map((s) => TEMPLATE_STEP_LABELS[s])}
        index={index}
        {...(creating ? {} : { onSelect: (i: number) => go(steps[i] ?? "info") })}
      />
      <form
        aria-label={template ? "템플릿 수정" : "템플릿 추가"}
        noValidate
        className="flex min-h-0 flex-1 flex-col"
        onSubmit={(e) => {
          e.preventDefault();
          if (current === "preview") {
            if (expanded) void save();
          } else next();
        }}
      >
        {problems.length || errors.length ? (
          <div className="px-6 pt-4">
            <Alert
              variant="error"
              title={errors.length ? "저장하지 못했어요" : "이 단계에서 고칠 것이 있어요"}
              description={
                <ul aria-label="구성 오류" className="list-disc pl-4">
                  {(errors.length ? errors : problems).map((p) => (
                    <li key={p}>{p}</li>
                  ))}
                </ul>
              }
            />
          </div>
        ) : null}
        <div className="flex min-h-0 flex-1 flex-col">
          {current === "info" ? (
            <div className="flex-1 overflow-y-auto p-6">
              <InfoStep
                draft={draft}
                onChange={(d) => {
                  setErrors([]);
                  setDraft(d);
                }}
                creating={creating}
                bootcampName={bootcampName}
                scopes={scopes}
              />
            </div>
          ) : current === "group" ? (
            <div className="flex-1 overflow-y-auto p-6">
              <GroupStep />
            </div>
          ) : current === "roles" ? (
            <RolesEditor superAdmin={!!access.data?.is_super_admin} />
          ) : current === "channels" ? (
            <ChannelsEditor />
          ) : preview ? (
            <TemplatePreview
              content={preview}
              example={shown}
              cohorts={cohorts}
              onExample={setExample}
              query={expansion}
            />
          ) : null}
        </div>
        <div className="flex items-center gap-2 border-t border-border bg-card px-6 py-3">
          <Button type="button" variant="ghost" onClick={onCancel}>
            취소
          </Button>
          <div className="flex-1" />
          {index > 0 ? (
            <Button type="button" variant="outline" onClick={() => go(steps[index - 1] ?? "info")}>
              이전
            </Button>
          ) : null}
          {current === "preview" ? (
            <Button type="submit" disabled={pending || !expanded || (!creating && !dirty)}>
              {creating ? "생성" : "저장"}
            </Button>
          ) : (
            <Button type="submit">{`다음 · ${TEMPLATE_STEP_LABELS[steps[index + 1] ?? "preview"]}`}</Button>
          )}
        </div>
      </form>
      <DiscardDialog blocker={blocker} />
    </TemplateEditingContext.Provider>
  );
}
