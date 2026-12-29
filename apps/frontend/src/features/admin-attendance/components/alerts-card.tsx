import { useQuery } from "@tanstack/react-query";
import { Bell, ChevronDown, ChevronRight, Mail, Send, TriangleAlert } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Controller, useWatch, type UseFormReturn } from "react-hook-form";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { SectionCard } from "@/components/section-card";
import { Button } from "@/components/ui/button";
import { HelpTip } from "@/components/ui/help-tip";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { DiscordMessage } from "@/features/admin-discord/components/discord-message";
import { cn } from "@/lib/utils";

import {
  noticePreviewsQuery,
  slackChannelsQuery,
  useSendDmTest,
  useSendSlackTest,
  type AttendanceSettings,
  type DayGuide,
  type DmKind,
  type SlackAlertKind,
} from "../api";
import type { SettingsForm } from "../form";
import { errorMessage } from "../labels";
import { SlackMessage } from "./slack-message";

type Kind<K> = { kind: K; label: string; note: (g: DayGuide | undefined) => string };
type Group<K> = { title: string; kinds: Kind<K>[] };

const at = (t: string | undefined, rest: string) => (t ? `${t} · ${rest}` : rest);

/** Slack 운영진 알림 종류 (T85·T89, 하루 순서로 묶음, 휴가는 V16) */
const SLACK_GROUPS: Group<SlackAlertKind>[] = [
  {
    title: "휴식",
    kinds: [
      {
        kind: "BREAK_OVER_LIMIT",
        label: "1회 휴식 초과",
        note: () => "한 번의 휴식이 제한을 넘을 때 · [제재 없음]·[경고 처리]",
      },
      { kind: "DAILY_BREAK_OVER", label: "1일 휴식 초과", note: () => "하루 휴식 합계가 제한을 넘을 때" },
      { kind: "NON_PARTICIPATION", label: "훈련 불참 발생", note: () => "1일 제한을 넘은 휴식이 끝날 때" },
    ],
  },
  {
    title: "처리 대상",
    kinds: [{ kind: "ABSENCE_TARGET", label: "결석 처리 대상", note: () => "훈련 불참이 소정 시간 절반 이상" }],
  },
  {
    title: "하루 마감",
    kinds: [
      { kind: "END_SUMMARY", label: "종료 요약", note: (g) => at(g?.end_summary_time, "출결 특이사항 정리") },
      { kind: "NO_CHECKOUT_SHARE", label: "전날 미퇴실 공유", note: () => "다음 감시일 09:00" },
    ],
  },
  {
    title: "휴가",
    kinds: [
      {
        kind: "VACATION_REQUESTED",
        label: "휴가 신청",
        note: () => "조교 + 매니저 · 수강생이 휴가를 신청할 때 · 처리하면 결과 줄로 고침",
      },
      {
        kind: "VACATION_CANCELED",
        label: "휴가 취소",
        note: () => "조교 + 매니저 · 수강생이 휴가를 취소할 때 · HRD-Net 취소 안내",
      },
    ],
  },
];

/** 수강생 Discord DM 종류 (T85·T88·T89, 휴가는 V16) */
const DM_GROUPS: Group<DmKind>[] = [
  {
    title: "입실 점검",
    kinds: [
      { kind: "QR_MISSING", label: "QR 미스캔", note: (g) => at(g?.qr_check_time, "입실 QR이 없을 때") },
      { kind: "ZEP_ABSENT", label: "ZEP 미입실", note: (g) => at(g?.zep_check_time, "ZEP에 들어오지 않았을 때") },
      { kind: "CAMERA_OFF", label: "카메라 OFF", note: (g) => at(g?.zep_check_time, "카메라가 꺼져 있을 때") },
    ],
  },
  {
    title: "휴식",
    kinds: [
      { kind: "BREAK_OVER_LIMIT", label: "1회 휴식 초과", note: () => "한 번의 휴식이 제한을 넘을 때" },
      { kind: "DAILY_BREAK_OVER", label: "1일 휴식 초과", note: () => "하루 휴식 합계가 제한을 넘을 때" },
      { kind: "BREAK_REMAINING", label: "잔여 휴식 안내", note: () => "휴식이 끝날 때 · 초과 없음" },
      { kind: "BREAK_OVERUSE", label: "휴식 초과 사용", note: () => "휴식이 끝날 때 · 초과분이 있을 때" },
    ],
  },
  {
    title: "처리 예정",
    kinds: [
      { kind: "ABSENCE_TARGET", label: "결석 처리 예정", note: () => "훈련 불참이 소정 시간 절반 이상" },
      { kind: "WARNING_CONFIRMED", label: "경고 부여 확정", note: () => "운영진이 [경고 처리]를 누르면" },
      { kind: "OUTING_TARGET", label: "외출 처리 예정", note: () => "그달 경고 2회째부터" },
    ],
  },
  {
    title: "다음 날",
    kinds: [{ kind: "NO_CHECKOUT", label: "미퇴실 자동 결석", note: () => "다음 감시일 09:00" }],
  },
  {
    title: "휴가",
    kinds: [
      { kind: "VACATION_APPROVED", label: "휴가 승인", note: () => "휴가 신청이 승인될 때" },
      { kind: "VACATION_REJECTED", label: "휴가 반려", note: () => "휴가 신청이 반려될 때 · 반려 사유" },
      {
        kind: "VACATION_STAFF_CANCELED",
        label: "운영진 휴가 취소",
        note: () => "운영진이 휴가를 직접 취소할 때 · 취소 사유",
      },
      {
        kind: "VACATION_REFUNDED",
        label: "휴가 취소 처리 완료",
        note: () => "취소한 휴가의 HRD 처리가 끝나 잔여일수가 복구될 때",
      },
    ],
  },
];

const HELP_STAFF = "담당 배정에서 정해져요. Slack 멤버 ID가 없는 사람은 알림에서 태그하지 못해요.";

/** 알림 (T91): 전체 스위치 줄 + 아래 '세부 알림 설정' 펼치기 → 상황 묶음별 종류 스위치·미리보기·시험 발송 */
export function AlertsCard({
  form,
  settings,
  cohortId,
  guide,
  canManage,
  dirty,
}: {
  form: UseFormReturn<SettingsForm>;
  settings: AttendanceSettings;
  cohortId: string;
  guide: DayGuide | undefined;
  canManage: boolean;
  dirty: boolean;
}) {
  const channels = useQuery({ ...slackChannelsQuery, enabled: !!settings.bootcamp_slack_channel_id });
  const channelName = channels.data?.items.find((c) => c.id === settings.bootcamp_slack_channel_id)?.name;
  const staff = [
    ...settings.alert_staff.assistants.map((s) => ({ ...s, role: "조교" })),
    ...settings.alert_staff.managers.map((s) => ({ ...s, role: "매니저" })),
  ];
  return (
    <SectionCard rows icon={Bell} title="알림" description="상황마다 운영진 Slack과 수강생 DM을 따로 켜고 꺼요.">
      <Channel
        form={form}
        cohortId={cohortId}
        guide={guide}
        canManage={canManage}
        dirty={dirty}
        type="slack"
        title="Slack 운영진 알림"
        description={
          settings.bootcamp_slack_channel_id
            ? `# ${channelName ?? "과정 알림 채널"}으로 보내요.`
            : "과정 알림 채널을 정하면 보내요."
        }
      />
      <Channel
        form={form}
        cohortId={cohortId}
        guide={guide}
        canManage={canManage}
        dirty={dirty}
        type="dm"
        title="수강생 Discord DM"
        description="수강생 Discord DM으로 보내요."
      />
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 px-5 py-4 md:px-6">
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="flex items-center gap-1.5 text-body-strong text-foreground">
            알림 담당
            <HelpTip label="알림 담당">{HELP_STAFF}</HelpTip>
          </span>
          <span className="text-body-sm text-muted-foreground">담당 배정에서 정해져요.</span>
        </div>
        {staff.length ? (
          <ul aria-label="알림 담당" className="flex max-w-90 flex-wrap justify-end gap-1.5">
            {staff.map((s) => (
              <li
                key={`${s.role}-${s.employee_id}`}
                title={s.slack_member_id ? undefined : "Slack 멤버 ID가 없어 태그하지 못해요"}
                className={cn(
                  "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-body-sm",
                  s.slack_member_id
                    ? "border-border bg-muted text-foreground"
                    : "border-destructive/50 bg-destructive/5 text-destructive-text",
                )}
              >
                {s.slack_member_id ? null : <TriangleAlert aria-label="Slack ID 없음" className="size-3.5" />}
                <span className="text-caption text-muted-foreground">{s.role}</span>
                {s.name}
              </li>
            ))}
          </ul>
        ) : (
          <span className="text-body-sm text-muted-foreground">담당 조교·매니저가 없어요</span>
        )}
      </div>
    </SectionCard>
  );
}

function Channel({
  form,
  cohortId,
  guide,
  canManage,
  dirty,
  type,
  title,
  description,
}: {
  form: UseFormReturn<SettingsForm>;
  cohortId: string;
  guide: DayGuide | undefined;
  canManage: boolean;
  dirty: boolean;
  type: "slack" | "dm";
  title: string;
  description: string;
}) {
  const [open, setOpen] = useState(false);
  const master = type === "slack" ? "slackAlerts" : "studentDm";
  const offName = type === "slack" ? "slackKindsOff" : "dmKindsOff";
  const on = useWatch({ control: form.control, name: master });
  const off = useWatch({ control: form.control, name: offName });
  const groups: Group<string>[] = type === "slack" ? SLACK_GROUPS : DM_GROUPS;
  const all = groups.flatMap((g) => g.kinds);
  const offLabels = all.filter((k) => off.includes(k.kind)).map((k) => k.label);
  const summary = offLabels.length
    ? `${all.length}종 중 ${all.length - offLabels.length}종 켬 · ${offLabels.join(", ")} 꺼짐`
    : `${all.length}종 모두 켬`;
  const panelId = `${type}-kinds`;
  return (
    <div>
      <div className="flex items-center gap-6 px-5 py-4 md:px-6">
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="text-body-strong text-foreground">{title}</span>
          <span className="text-body-sm text-muted-foreground">{description}</span>
        </div>
        <Controller
          control={form.control}
          name={master}
          render={({ field }) => <Switch aria-label={title} checked={field.value} onCheckedChange={field.onChange} />}
        />
      </div>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((o) => !o)}
        className={cn(
          "flex w-full items-center gap-2 border-t border-border px-5 py-2.5 text-left outline-none transition-colors hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring md:px-6",
          open ? "bg-sidebar-accent text-primary-text" : "text-foreground",
        )}
      >
        {open ? <ChevronDown aria-hidden className="size-4" /> : <ChevronRight aria-hidden className="size-4" />}
        <span className="flex-1 text-body-sm font-medium">세부 알림 설정</span>
        <span className="truncate text-caption text-muted-foreground">{summary}</span>
      </button>
      {open ? (
        <div id={panelId} className={cn("flex flex-col gap-4 bg-muted/40 px-5 pt-3 pb-5 md:px-6", !on && "opacity-60")}>
          {!on ? (
            <p className="text-caption text-muted-foreground">전체 스위치가 꺼져 있어 아래 종류도 보내지 않아요.</p>
          ) : null}
          <Controller
            control={form.control}
            name={offName}
            render={({ field }) => (
              <>
                {groups.map((g) => (
                  <div key={g.title} className="flex flex-col gap-2">
                    <span className="text-caption text-muted-foreground">{g.title}</span>
                    <ul
                      aria-label={`${title} ${g.title}`}
                      className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card"
                    >
                      {g.kinds.map((k) => (
                        <KindRow
                          key={k.kind}
                          type={type}
                          kind={k.kind}
                          label={k.label}
                          note={k.note(guide)}
                          checked={!field.value.includes(k.kind)}
                          onChecked={(c) =>
                            field.onChange(
                              c ? field.value.filter((v) => v !== k.kind) : [...field.value, k.kind].sort(),
                            )
                          }
                          cohortId={cohortId}
                          canManage={canManage}
                          dirty={dirty}
                        />
                      ))}
                    </ul>
                  </div>
                ))}
              </>
            )}
          />
        </div>
      ) : null}
    </div>
  );
}

function KindRow({
  type,
  kind,
  label,
  note,
  checked,
  onChecked,
  cohortId,
  canManage,
  dirty,
}: {
  type: "slack" | "dm";
  kind: string;
  label: string;
  note: string;
  checked: boolean;
  onChecked: (checked: boolean) => void;
  cohortId: string;
  canManage: boolean;
  dirty: boolean;
}) {
  const [open, setOpen] = useState(false);
  return (
    <li>
      <div className="flex items-center gap-3 px-4 py-3">
        <button
          type="button"
          aria-expanded={open}
          aria-label={`${label} 미리보기 ${open ? "접기" : "펼치기"}`}
          onClick={() => setOpen((o) => !o)}
          className="flex min-w-0 flex-1 items-center gap-3 rounded-md text-left outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          {open ? (
            <ChevronDown aria-hidden className="size-4 shrink-0 text-primary" />
          ) : (
            <ChevronRight aria-hidden className="size-4 shrink-0 text-muted-foreground" />
          )}
          <span className="flex min-w-0 flex-col">
            <span className="text-body-strong text-foreground">{label}</span>
            <span className="text-caption text-muted-foreground">{note}</span>
          </span>
        </button>
        <Switch aria-label={label} checked={checked} onCheckedChange={onChecked} />
      </div>
      {open ? <Preview type={type} kind={kind} cohortId={cohortId} canManage={canManage} dirty={dirty} /> : null}
    </li>
  );
}

function Preview({
  type,
  kind,
  cohortId,
  canManage,
  dirty,
}: {
  type: "slack" | "dm";
  kind: string;
  cohortId: string;
  canManage: boolean;
  dirty: boolean;
}) {
  const previews = useQuery(noticePreviewsQuery(cohortId));
  // 미리보기의 보낸 시각은 펼친 때로 고정한다
  const [openedAt] = useState(() => new Date());
  const slackTest = useSendSlackTest(cohortId);
  const dmTest = useSendDmTest(cohortId);
  const pending = slackTest.isPending || dmTest.isPending;
  const fail = (e: Error) => toast.error(errorMessage(e instanceof ApiError ? e.code : undefined, "보내지 못했어요."));

  let body: ReactNode;
  if (previews.isPending)
    body = (
      <div className="flex justify-center py-6">
        <Spinner />
      </div>
    );
  else if (previews.isError)
    body = <p className="py-4 text-body-sm text-muted-foreground">미리보기를 불러오지 못했어요.</p>;
  else if (type === "slack") {
    const p = previews.data.slack.find((s) => s.kind === kind);
    body = p ? <SlackMessage preview={p} mentionNames={previews.data.mention_names} /> : null;
  } else {
    const p = previews.data.dm.find((d) => d.kind === kind);
    body = p ? <DiscordMessage body={p.content} at={openedAt} botName="OZ 봇" /> : null;
  }

  const send = () => {
    if (type === "slack")
      slackTest.mutate(kind as SlackAlertKind, {
        onSuccess: (r) =>
          r.sent
            ? toast.success("과정 알림 채널로 시험 발송했어요")
            : toast.info("Slack 발송이 꺼져 있어 보내지 않았어요"),
        onError: fail,
      });
    else
      dmTest.mutate(kind as DmKind, {
        onSuccess: (r) =>
          r.sent
            ? toast.success("내 디스코드 DM으로 보냈어요")
            : toast.info("디스코드 발송이 꺼져 있어 보내지 않았어요"),
        onError: fail,
      });
  };

  return (
    <div className="flex flex-col gap-3 border-t border-border bg-muted/30 px-4 py-4">
      {body}
      <div className="flex flex-wrap items-center gap-3">
        <span className="min-w-0 flex-1 text-caption text-muted-foreground">
          {dirty ? "저장된 설정의 " : ""}예시 값으로 채운 문구예요.{" "}
          {type === "slack" ? "시험 발송은 과정 알림 채널로 가요." : "시험 발송은 내 Discord DM으로 가요."}
        </span>
        {canManage ? (
          <Button type="button" variant="outline" size="sm" disabled={pending} onClick={send}>
            {type === "slack" ? <Send aria-hidden /> : <Mail aria-hidden />}
            {type === "slack" ? "알림 채널로 시험 발송" : "내 Discord로 시험 발송"}
          </Button>
        ) : null}
      </div>
    </div>
  );
}
