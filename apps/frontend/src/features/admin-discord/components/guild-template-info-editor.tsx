import { useId } from "react";

import { PanelRow, PanelSection } from "@/components/panel";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";

import { DESCRIPTION_LIMIT, NAME_LIMIT, type GuildTemplateDraft } from "../guild-template-draft";
import { GuildTemplateScopeBadge } from "./guild-template-parts";

const COMMON = "common";

/**
 * 위저드 기본 정보 단계 (F137): 이름·설명·과정(범위는 추가 때만 고른다).
 * 사용자 변수·여러 개 만들기는 쓰는 자리(이름 칸의 [+ 값 넣기], 항목의 여러 개 만들기)에서 만든다.
 */
export function InfoStep({
  draft,
  onChange,
  creating,
  bootcampName,
  scopes,
}: {
  draft: GuildTemplateDraft;
  onChange: (next: GuildTemplateDraft) => void;
  creating: boolean;
  bootcampName: string | null;
  /** 추가 때 고를 수 있는 범위 */
  scopes: { common: boolean; bootcamps: [string, string][] };
}) {
  const id = useId();
  const scopeValue = draft.bootcampId === undefined ? "" : (draft.bootcampId ?? COMMON);
  return (
    <PanelSection title="기본 정보">
      <PanelRow label="이름" htmlFor={`${id}-name`}>
        <Input
          id={`${id}-name`}
          value={draft.name}
          maxLength={NAME_LIMIT}
          placeholder="예: 기본 기수 서버"
          onChange={(e) => onChange({ ...draft, name: e.target.value })}
        />
      </PanelRow>
      <PanelRow label="설명" htmlFor={`${id}-desc`} top="text">
        <Textarea
          id={`${id}-desc`}
          value={draft.description}
          maxLength={DESCRIPTION_LIMIT}
          rows={2}
          placeholder="어떤 서버에 쓰는 구성인지 적어 두면 고를 때 편해요."
          onChange={(e) => onChange({ ...draft, description: e.target.value })}
          className="font-normal"
        />
      </PanelRow>
      <PanelRow
        label="과정"
        help="과정 템플릿은 그 과정의 기수에만, 공통 템플릿은 모든 과정의 기수에 쓸 수 있어요. 만든 뒤에는 바꿀 수 없어요."
        {...(creating ? { htmlFor: `${id}-scope` } : {})}
      >
        {creating ? (
          <Select value={scopeValue} onValueChange={(v) => onChange({ ...draft, bootcampId: v === COMMON ? null : v })}>
            <SelectTrigger id={`${id}-scope`} className="w-72">
              <SelectValue placeholder="과정을 고르세요" />
            </SelectTrigger>
            <SelectContent>
              {scopes.common ? <SelectItem value={COMMON}>공통 (모든 과정)</SelectItem> : null}
              {scopes.bootcamps.map(([bid, name]) => (
                <SelectItem key={bid} value={bid}>
                  {name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        ) : (
          <span className="flex items-center gap-2">
            <GuildTemplateScopeBadge bootcampId={draft.bootcampId ?? null} />
            {bootcampName ?? "모든 과정"}
          </span>
        )}
      </PanelRow>
    </PanelSection>
  );
}
