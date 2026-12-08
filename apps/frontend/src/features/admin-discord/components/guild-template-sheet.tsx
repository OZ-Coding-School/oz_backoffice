import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { Ellipsis } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { ErrorState } from "@/components/error-state";
import { PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { HelpTip } from "@/components/ui/help-tip";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { errorText } from "@/features/admin-org/text";
import { staffAccessQuery } from "@/features/staff/api";
import { formatKstDayTime } from "@/lib/datetime";

import { DANGEROUS_PERMISSIONS, PERMISSION_LABELS } from "../api";
import {
  roleCount,
  canCreateGuildTemplate,
  canManageGuildTemplate,
  fillGroupValue,
  groupRoleEntries,
  guildTemplateQuery,
  groupVariable,
  TEMPLATE_KIND_LABELS,
  useDeleteGuildTemplate,
  type GuildTemplate,
} from "../guild-templates";
import type { TemplateStep } from "../guild-template-wizard";
import { TemplateWizard } from "./guild-template-wizard";
import { GuildTemplateScopeBadge, TemplateTabs } from "./guild-template-parts";
import { TemplateChannelsTab, TemplateRolesTab } from "./guild-template-tabs";
import type { GuildTemplatesSearch } from "./guild-templates-page";

const EVERYONE_HELP = "서버의 모든 멤버가 기본으로 가지는 권한이에요. 비워 두면 서버 설정을 건드리지 않아요.";

/**
 * 서버 템플릿 패널 (F131·F137·F138): 넓은 오른쪽 패널, 탭 정보 · 역할 · 채널. 머리에 [수정]·⋯(복제·삭제).
 * `id`가 `new`이면 추가(`search.copy`가 있으면 그 템플릿 복제) 위저드, `search.step`이 있으면 수정 위저드.
 */
export function GuildTemplateSheet({
  id,
  search,
  onClose,
}: {
  id: string;
  search: GuildTemplatesSearch;
  onClose: () => void;
}) {
  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined} className="w-220">
        {id === "new" ? (
          <NewTemplate key={search.copy ?? "new"} search={search} onClose={onClose} />
        ) : (
          <TemplateDetail key={id} id={id} search={search} onClose={onClose} />
        )}
      </SheetContent>
    </Sheet>
  );
}

function useOpenTemplate(search: GuildTemplatesSearch) {
  const navigate = useNavigate();
  return (template: string, copy?: string, step?: TemplateStep) =>
    void navigate({
      to: "/admin/discord/guild-templates",
      search: { ...search, template, copy, tab: undefined, step },
    });
}

/** 추가: 빈 구성 또는 복제할 템플릿을 불러와 위저드로 (F137) */
function NewTemplate({ search, onClose }: { search: GuildTemplatesSearch; onClose: () => void }) {
  const copy = useQuery({ ...guildTemplateQuery(search.copy ?? ""), enabled: !!search.copy });
  const access = useQuery(staffAccessQuery);
  const open = useOpenTemplate(search);
  if (!access.data || (search.copy && copy.isPending)) {
    return (
      <>
        <PanelHead title="서버 템플릿 추가" description="불러오는 중" onClose={onClose} />
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      </>
    );
  }
  if (!canCreateGuildTemplate(access.data)) {
    return (
      <>
        <PanelHead title="서버 템플릿 추가" description="서버 템플릿" onClose={onClose} />
        <div className="p-6">
          <ErrorState
            title="템플릿을 만들 권한이 없어요"
            description="서버 템플릿 관리 권한이 있는 범위에서만 만들 수 있어요."
          />
        </div>
      </>
    );
  }
  if (search.copy && copy.isError) {
    return (
      <>
        <PanelHead title="서버 템플릿 추가" description="복제" onClose={onClose} />
        <div className="p-6">
          <ErrorState title="복제할 템플릿을 불러오지 못했어요" description={errorText(copy.error)} />
        </div>
      </>
    );
  }
  return (
    <TemplateWizard
      {...(copy.data ? { copy: copy.data } : {})}
      bootcamp={search.bootcamp}
      step={search.step}
      onStep={(step) => open("new", search.copy, step)}
      onCancel={onClose}
      onSaved={(created) => open(created.id)}
    />
  );
}

function TemplateDetail({ id, search, onClose }: { id: string; search: GuildTemplatesSearch; onClose: () => void }) {
  const template = useQuery(guildTemplateQuery(id));
  const access = useQuery(staffAccessQuery);
  const open = useOpenTemplate(search);
  const [deleting, setDeleting] = useState(false);

  if (template.isPending) {
    return (
      <>
        <PanelHead title="서버 템플릿" description="불러오는 중" onClose={onClose} />
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      </>
    );
  }
  if (template.isError) {
    const notFound = template.error instanceof ApiError && template.error.status === 404;
    return (
      <>
        <PanelHead title="서버 템플릿" description="서버 템플릿" onClose={onClose} />
        <div className="p-6">
          <ErrorState
            title={notFound ? "템플릿을 찾을 수 없어요" : "템플릿을 불러오지 못했어요"}
            {...(notFound ? { description: "삭제됐거나 볼 수 있는 범위 밖의 템플릿이에요." } : {})}
            {...(notFound ? {} : { onRetry: () => void template.refetch() })}
          />
        </div>
      </>
    );
  }
  const t = template.data;
  const canManage = !!access.data && canManageGuildTemplate(access.data, t.bootcamp_id);
  const canCopy = !!access.data && canCreateGuildTemplate(access.data);

  if (search.step && canManage) {
    return (
      <TemplateWizard
        template={t}
        step={search.step}
        onStep={(step) => open(t.id, undefined, step)}
        onCancel={() => open(t.id)}
        onSaved={() => open(t.id)}
      />
    );
  }
  return (
    <>
      <PanelHead
        title={t.name}
        description={`서버 템플릿 · ${t.bootcamp_name ?? "모든 과정"}`}
        badges={<GuildTemplateScopeBadge bootcampId={t.bootcamp_id} />}
        actions={
          canManage || canCopy ? (
            <>
              {canManage ? (
                <Button variant="outline" size="sm" onClick={() => open(t.id, undefined, "info")}>
                  수정
                </Button>
              ) : null}
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="outline" size="sm" aria-label="더보기" className="px-2">
                    <Ellipsis />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="min-w-36">
                  {canCopy ? <DropdownMenuItem onSelect={() => open("new", t.id)}>복제</DropdownMenuItem> : null}
                  {canManage ? (
                    <DropdownMenuItem className="text-destructive-text" onSelect={() => setDeleting(true)}>
                      삭제
                    </DropdownMenuItem>
                  ) : null}
                </DropdownMenuContent>
              </DropdownMenu>
            </>
          ) : null
        }
        onClose={onClose}
      />
      <TemplateTabs search={search} counts={{ roles: roleCount(t), channels: t.counts.channels }} />
      {search.tab === "roles" ? (
        <TemplateRolesTab content={t.content} />
      ) : search.tab === "channels" ? (
        <TemplateChannelsTab content={t.content} />
      ) : (
        <InfoTab template={t} />
      )}
      {deleting ? <DeleteDialog template={t} onClose={() => setDeleting(false)} onDeleted={onClose} /> : null}
    </>
  );
}

/** 만들어질 역할에 보여 줄 예시 그룹 수 */
const SHOWN_GROUPS = 3;

/** 정보 탭: 기본 정보 · 사용자 변수(적용할 때 물어보는 값) · 그룹(그룹형만) · @everyone 권한 */
function InfoTab({ template: t }: { template: GuildTemplate }) {
  const c = t.content;
  const variables = c.variables ?? [];
  const label = groupVariable(c);
  const exampleValues = (c.group?.example_values ?? []).map((v) => v.trim()).filter(Boolean);
  return (
    <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
      <PanelSection title="기본 정보">
        <PanelRow label="범위">
          <span className="flex items-center gap-2">
            <GuildTemplateScopeBadge bootcampId={t.bootcamp_id} />
            {t.bootcamp_name ?? "모든 과정"}
          </span>
        </PanelRow>
        <PanelRow label="유형">{TEMPLATE_KIND_LABELS[c.kind ?? "BASIC"]}</PanelRow>
        <PanelRow label="설명" top="text">
          {t.description ? (
            <span className="font-normal whitespace-pre-wrap">{t.description}</span>
          ) : (
            <span className="text-muted-foreground">—</span>
          )}
        </PanelRow>
        <PanelRow label="구성">
          <span className="tabular-nums">
            {`역할 ${roleCount(t)}개 · 카테고리 ${t.counts.categories}개 · 채널 ${t.counts.channels}개`}
          </span>
        </PanelRow>
        <PanelRow label="적용한 기수" help="이 템플릿을 한 번이라도 적용한 기수 수예요.">
          {t.applied_cohort_count ? `${t.applied_cohort_count}개` : "아직 없음"}
        </PanelRow>
        <PanelRow label="수정일">{t.updated_at ? formatKstDayTime(t.updated_at) : "—"}</PanelRow>
      </PanelSection>

      <PanelSection
        title={`사용자 변수 ${variables.length}개`}
        actions={
          <HelpTip label="사용자 변수">
            {"적용할 때 물어보는 값이에요. 이름에 {이름}으로 넣으면 적용할 때 입력한 값으로 바뀌어요."}
          </HelpTip>
        }
      >
        {variables.length ? (
          <ul aria-label="사용자 변수" className="flex flex-col gap-2">
            {variables.map((v) => (
              <li
                key={v.name}
                aria-label={v.name}
                className="flex items-center gap-3 rounded-lg border border-border bg-muted/40 px-3 py-2.5"
              >
                <span className="text-body-strong text-foreground">{`{${v.name}}`}</span>
                <span className="text-caption text-muted-foreground">
                  {v.default ? `기본값 ${v.default}` : "기본값 없음 (적용할 때 꼭 입력)"}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-body text-muted-foreground">
            사용자 변수가 없어요. 이름에는 {"{과정 코드}"}·{"{과정명}"}·{"{기수}"}만 써요.
          </p>
        )}
      </PanelSection>

      {label && c.group ? (
        <PanelSection title="그룹 정보">
          <PanelRow label="그룹 변수" help="역할·카테고리·채널 이름에 넣으면 그룹마다 그 그룹의 값으로 바뀌어요.">
            <Badge variant="info">{`{${label}}`}</Badge>
          </PanelRow>
          <PanelRow
            label="기본 그룹"
            top="text"
            help="기수에 적용할 때 이 목록이 미리 채워지고, 그때 더하거나 빼거나 고칠 수 있어요."
          >
            <span className="font-normal">{exampleValues.join(", ") || "—"}</span>
          </PanelRow>
          <PanelRow label="역할 구분">{(c.group.role_kinds ?? []).map((k) => k.name).join(", ") || "없음"}</PanelRow>
          <PanelRow label="만들어질 역할" top="text">
            {exampleValues.length ? (
              <span className="flex flex-col gap-1 font-normal">
                <ul aria-label="만들어질 역할" className="flex flex-col gap-1">
                  {exampleValues.slice(0, SHOWN_GROUPS).map((v) => (
                    <li key={v}>
                      {groupRoleEntries(c)
                        .map((r) => fillGroupValue(r.name, label, v))
                        .join(", ")}
                    </li>
                  ))}
                </ul>
                <span className="text-caption text-muted-foreground">
                  {`${exampleValues.length > SHOWN_GROUPS ? "… " : ""}기본값으로 총 ${exampleValues.length * groupRoleEntries(c).length}개. 적용할 때 목록을 고치면 그 목록으로 만들어요.`}
                </span>
              </span>
            ) : (
              <span className="text-muted-foreground">—</span>
            )}
          </PanelRow>
        </PanelSection>
      ) : null}

      {/* 그룹형은 @everyone 권한을 두지 않는다 (G39) */}
      {c.group ? null : (
        <PanelSection title="@everyone 권한">
          {c.everyone_permissions === null || c.everyone_permissions === undefined ? (
            <p className="text-body text-muted-foreground">서버의 @everyone 권한을 건드리지 않아요.</p>
          ) : c.everyone_permissions.length === 0 ? (
            <p className="text-body text-foreground">모든 권한을 꺼요.</p>
          ) : (
            <ul aria-label="@everyone 권한" className="flex flex-wrap gap-1.5">
              {c.everyone_permissions.map((p) => (
                <li key={p}>
                  <Badge variant={DANGEROUS_PERMISSIONS.has(p) ? "warning" : "outline"}>{PERMISSION_LABELS[p]}</Badge>
                </li>
              ))}
            </ul>
          )}
          <p className="text-caption text-muted-foreground">{EVERYONE_HELP}</p>
        </PanelSection>
      )}
    </div>
  );
}

function DeleteDialog({
  template: t,
  onClose,
  onDeleted,
}: {
  template: GuildTemplate;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const remove = useDeleteGuildTemplate(t.id);
  const [error, setError] = useState<string | null>(null);
  const onConfirm = async () => {
    setError(null);
    try {
      await remove.mutateAsync();
      toast.success(`${t.name} 템플릿을 삭제했어요`);
      onDeleted();
    } catch (e) {
      setError(errorText(e));
    }
  };
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">템플릿을 삭제할까요?</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {t.name} 템플릿을 삭제해요. 이미 적용한 기수 서버의 역할·채널은 그대로 두고, 적용 이력도 남아요.
        </DialogDescription>
        {error ? <Alert variant="error" title={error} /> : null}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            취소
          </Button>
          <Button variant="destructive" disabled={remove.isPending} onClick={() => void onConfirm()}>
            삭제
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
