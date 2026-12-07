import { useQuery } from "@tanstack/react-query";
import { useBlocker } from "@tanstack/react-router";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { PanelHead } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { DiscardDialog } from "@/features/admin-org/components/shared";
import { errorText } from "@/features/admin-org/text";
import { staffAccessQuery } from "@/features/staff/api";
import { cn } from "@/lib/utils";

import {
  contentForSave,
  copyDraft,
  draftOf,
  draftProblems,
  EMPTY_CONTENT,
  sameDraft,
  type GuildTemplateDraft,
} from "../guild-template-draft";
import {
  templateErrors,
  useCreateGuildTemplate,
  useUpdateGuildTemplate,
  writableScopes,
  type GuildTemplate,
} from "../guild-templates";
import { InfoEditor } from "./guild-template-info-editor";
import { TemplateTabs } from "./guild-template-parts";
import { RolesEditor } from "./guild-template-roles-editor";
import { TemplateChannelsTab } from "./guild-template-tabs";
import type { GuildTemplatesSearch } from "./guild-templates-page";

const templateOf = (search: object) => ("template" in search ? search.template : undefined);

/**
 * 서버 템플릿 수정 모드 (F132): 조회와 같은 탭이 수정 칸이 되고, 아래 막대 [저장]으로 구성을 통째로 보낸다.
 * `template`이 있으면 수정, 없으면 추가(`copy`가 있으면 그 구성으로 시작). 채널 탭 편집은 FD-6b-3.
 */
export function TemplateEditor({
  template,
  copy,
  search,
  onCancel,
  onSaved,
}: {
  template?: GuildTemplate;
  copy?: GuildTemplate;
  search: GuildTemplatesSearch;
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
    // 목록에서 과정을 골라 두었으면 그 과정으로 시작한다
    const picked = scopes.bootcamps.some(([b]) => b === search.bootcamp) ? search.bootcamp : undefined;
    return { name: "", description: "", bootcampId: picked, content: EMPTY_CONTENT };
  });
  const [draft, setDraft] = useState(initial);
  const [errors, setErrors] = useState<string[]>([]);
  const [discarding, setDiscarding] = useState(false);
  const create = useCreateGuildTemplate();
  const update = useUpdateGuildTemplate(template?.id ?? "");
  const pending = create.isPending || update.isPending;
  const dirty = !sameDraft(draft, initial);
  // 저장한 뒤 패널을 옮길 때는 묻지 않는다
  const saved = useRef(false);
  const blocker = useBlocker({
    // 탭 이동(같은 패널의 ?tab=)은 막지 않는다
    shouldBlockFn: ({ current, next }) =>
      dirty &&
      !saved.current &&
      (next.pathname !== current.pathname || templateOf(next.search) !== templateOf(current.search)),
    enableBeforeUnload: () => dirty && !saved.current,
    withResolver: true,
  });

  const bootcampName =
    template?.bootcamp_name ??
    scopes.bootcamps.find(([b]) => b === draft.bootcampId)?.[1] ??
    copy?.bootcamp_name ??
    null;
  const counts = {
    roles: (draft.content.roles ?? []).length,
    channels: [...(draft.content.channels ?? []), ...(draft.content.categories ?? []).flatMap((c) => c.channels ?? [])]
      .length,
  };

  const onSave = async () => {
    const problems = draftProblems(draft, creating);
    if (problems.length) {
      setErrors(problems);
      return;
    }
    setErrors([]);
    const body = {
      name: draft.name.trim(),
      description: draft.description.trim() || null,
      content: contentForSave(draft.content),
    };
    try {
      if (template) {
        const result = await update.mutateAsync(body);
        saved.current = true;
        toast.success(`${result.name} 템플릿을 저장했어요`);
        onSaved(result);
      } else {
        const result = await create.mutateAsync({ ...body, bootcamp_id: draft.bootcampId ?? null });
        saved.current = true;
        toast.success(`${result.name} 템플릿을 만들었어요`);
        onSaved(result);
      }
    } catch (e) {
      setErrors(templateErrors(e, errorText));
    }
  };
  const onCancelClick = () => {
    // 추가는 패널을 닫으며 이동 확인 창이 묻는다
    if (dirty && !creating) setDiscarding(true);
    else onCancel();
  };

  return (
    <>
      <PanelHead
        title={template ? `${template.name} 수정` : "서버 템플릿 추가"}
        description={creating ? (copy ? `${copy.name}에서 복제` : "새 서버 템플릿") : "서버 템플릿 수정"}
        onClose={onCancelClick}
      />
      <TemplateTabs search={search} counts={counts} />
      <form
        aria-label={template ? "템플릿 수정" : "템플릿 추가"}
        className="flex min-h-0 flex-1 flex-col"
        onSubmit={(e) => {
          e.preventDefault();
          void onSave();
        }}
      >
        {errors.length ? (
          <div className="px-6 pt-4">
            <Alert
              variant="error"
              title="저장하지 못했어요"
              description={
                <ul aria-label="구성 오류" className="list-disc pl-4">
                  {errors.map((e) => (
                    <li key={e}>{e}</li>
                  ))}
                </ul>
              }
            />
          </div>
        ) : null}
        <div className="flex min-h-0 flex-1 flex-col">
          {search.tab === "roles" ? (
            <RolesEditor draft={draft} onChange={setDraft} superAdmin={!!access.data?.is_super_admin} />
          ) : search.tab === "channels" ? (
            <TemplateChannelsTab content={draft.content} />
          ) : (
            <div className="flex-1 overflow-y-auto p-6">
              <InfoEditor
                draft={draft}
                onChange={setDraft}
                creating={creating}
                bootcampName={bootcampName}
                scopes={scopes}
                superAdmin={!!access.data?.is_super_admin}
              />
            </div>
          )}
        </div>
        <div className="flex items-center gap-3 border-t border-border bg-card px-6 py-3">
          <span
            aria-hidden
            className={cn("size-2 rounded-full", dirty || creating ? "bg-warning" : "bg-muted-foreground/40")}
          />
          <span className="flex-1 text-body text-foreground">
            {creating ? "새 템플릿을 만들고 있어요" : dirty ? "저장하지 않은 변경이 있어요" : "바뀐 내용이 없어요"}
          </span>
          <Button type="button" variant="outline" onClick={onCancelClick}>
            취소
          </Button>
          <Button type="submit" disabled={pending || (!creating && !dirty)}>
            {creating ? "만들기" : "저장"}
          </Button>
        </div>
      </form>
      {discarding ? (
        <Dialog open onOpenChange={(open) => (open ? undefined : setDiscarding(false))}>
          <DialogContent className="flex max-w-110 flex-col gap-4 p-6">
            <DialogTitle className="text-h2 text-foreground">저장하지 않은 변경이 있어요</DialogTitle>
            <DialogDescription className="text-body text-muted-foreground">
              수정을 그만두면 고친 내용이 사라져요.
            </DialogDescription>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setDiscarding(false)}>
                계속 고치기
              </Button>
              <Button variant="destructive" onClick={onCancel}>
                버리고 그만두기
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
      <DiscardDialog blocker={blocker} />
    </>
  );
}
