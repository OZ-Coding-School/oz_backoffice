import { useQuery } from "@tanstack/react-query";
import { Link, useBlocker } from "@tanstack/react-router";
import { RefreshCw } from "lucide-react";
import { useId, useMemo, useState } from "react";
import { toast } from "sonner";

import { DiscordIcon } from "@/components/icons/discord";
import { PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { DiscardDialog } from "@/features/admin-org/components/shared";
import { errorText } from "@/features/admin-org/text";
import { hasPermission, hasPermissionIn, staffAccessQuery, type StaffCohort } from "@/features/staff/api";
import { cn } from "@/lib/utils";
import { pickableCohorts } from "@/features/staff/current-cohort";

import {
  cohortLabel,
  GUILD_TYPE_LABELS,
  GUILD_TYPE_ORDER,
  useConnectGuild,
  useRefreshGuild,
  useDisconnectGuild,
  type DiscordGuild,
  type DiscordGuildType,
} from "../api";
import { BotHealthSection } from "./bot-health";
import type { ApplyStep } from "../guild-template-apply";
import { ChannelsTab } from "./channels-tab";
import { GuildTemplatesTab } from "./guild-template-apply-tab";
import { RolesTab } from "./roles-tab";
import type { GuildSheetTab, GuildsSearch } from "./guilds-page";
import { GuildAvatar, GuildTypeBadge, LinkBadge } from "./parts";

const NUMBER = new Intl.NumberFormat("ko-KR");
const TYPE_HELP =
  "기수 서버는 그 기수의 역할부여·예약 메시지 작업이 쓰고, 수료생·취업지원 서버는 전체 운영 서버예요. 기수 하나에 서버 하나만 연결해요.";
const COUNT_HELP = "Discord가 주는 대략적인 값이에요.";

/** 서버 패널 (F68·F118): 서버 정보 · 연결. 미연결이면 [연결] → 같은 자리에서 종류·기수 고르기, 연결됨이면 [연결 해제] */
export function GuildSheet({
  guild: g,
  guilds,
  canManage,
  search,
  onSelectChannel,
  onSelectRole,
  onApply,
  onApplication,
  onClose,
}: {
  guild: DiscordGuild;
  guilds: DiscordGuild[];
  canManage: boolean;
  search: GuildsSearch;
  onSelectChannel: (id: string | undefined) => void;
  onSelectRole: (id: string | undefined) => void;
  onApply: (step: ApplyStep | undefined) => void;
  onApplication: (id: string | undefined) => void;
  onClose: () => void;
}) {
  const access = useQuery(staffAccessQuery);
  // 템플릿 탭은 기수 서버에만 (F135)
  const templateCohort =
    g.guild_type === "COHORT" &&
    g.cohort &&
    access.data &&
    hasPermissionIn(access.data, "discord.guild_template.read", g.cohort)
      ? g.cohort
      : null;
  const [connecting, setConnecting] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const linked = !!g.guild_type;
  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined} className="w-220">
        <PanelHead
          title={g.name}
          description={`디스코드 서버 · ${g.id}`}
          badges={
            connecting ? (
              <Badge variant="info">연결 중</Badge>
            ) : (
              <>
                <LinkBadge linked={linked} />
                {g.guild_type ? <GuildTypeBadge type={g.guild_type} /> : null}
              </>
            )
          }
          actions={
            connecting ? null : (
              <>
                <RefreshButton guildId={g.id} />
                {canManage ? (
                  <ConnectionAction
                    linked={linked}
                    onConnect={() => setConnecting(true)}
                    onDisconnect={() => setDisconnecting(true)}
                  />
                ) : null}
              </>
            )
          }
          onClose={onClose}
        />
        {connecting ? (
          <ConnectForm guild={g} guilds={guilds} onDone={() => setConnecting(false)} />
        ) : (
          <>
            <SheetTabs search={search} templates={!!templateCohort} />
            {search.tab === "templates" && templateCohort ? (
              <GuildTemplatesTab
                guild={g}
                cohort={templateCohort}
                apply={search.apply}
                application={search.application}
                onApply={onApply}
                onApplication={onApplication}
              />
            ) : search.tab === "channels" ? (
              <ChannelsTab guildId={g.id} selected={search.channel} canManage={canManage} onSelect={onSelectChannel} />
            ) : search.tab === "roles" ? (
              <RolesTab guildId={g.id} selected={search.role} canManage={canManage} onSelect={onSelectRole} />
            ) : (
              <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
                <InfoSection guild={g} />
                <PanelSection title="연결">
                  <PanelRow label="상태">{linked ? "연결됨" : "미연결"}</PanelRow>
                  <PanelRow label="종류" help={TYPE_HELP}>
                    {g.guild_type ? `${GUILD_TYPE_LABELS[g.guild_type]} 서버` : "—"}
                  </PanelRow>
                  {g.guild_type === "COHORT" ? (
                    <PanelRow label="연결 기수">{g.cohort ? <CohortValue cohort={g.cohort} /> : "—"}</PanelRow>
                  ) : null}
                </PanelSection>
                {!linked ? (
                  <p className="text-caption text-muted-foreground">
                    연결하지 않은 서버는 봇 작업의 대상이 될 수 없어요.
                  </p>
                ) : null}
                <BotHealthSection guildId={g.id} />
              </div>
            )}
          </>
        )}
        {disconnecting ? <DisconnectDialog guild={g} onClose={() => setDisconnecting(false)} /> : null}
      </SheetContent>
    </Sheet>
  );
}

/** 탭: 정보 · 채널 · 역할 (F119) · 템플릿(기수 서버, F135) */
const TABS: { value: GuildSheetTab | undefined; label: string }[] = [
  { value: undefined, label: "정보" },
  { value: "channels", label: "채널" },
  { value: "roles", label: "역할" },
  { value: "templates", label: "템플릿" },
];

function SheetTabs({ search, templates }: { search: GuildsSearch; templates: boolean }) {
  return (
    <nav aria-label="서버 패널" className="border-b border-border px-6">
      <ul className="flex gap-1">
        {TABS.filter((t) => templates || t.value !== "templates").map((t) => (
          <li key={t.label}>
            <Link
              to="/admin/discord/guilds"
              search={{
                ...search,
                tab: t.value,
                channel: undefined,
                role: undefined,
                apply: undefined,
                application: undefined,
              }}
              aria-current={search.tab === t.value ? "page" : undefined}
              className={cn(
                "-mb-px inline-flex h-10 items-center border-b-2 px-3 text-body outline-none focus-visible:ring-2 focus-visible:ring-ring",
                search.tab === t.value
                  ? "border-primary text-primary-text"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {t.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** [새로고침]: 서버 정보를 캐시 없이 다시 읽고 봇 점검도 다시 한다 */
function RefreshButton({ guildId }: { guildId: string }) {
  const refresh = useRefreshGuild(guildId);
  const onClick = async () => {
    try {
      await refresh.mutateAsync();
      toast.success("Discord에서 서버 정보를 다시 읽었어요");
    } catch (e) {
      toast.error(errorText(e));
    }
  };
  return (
    <Button variant="outline" size="sm" onClick={() => void onClick()} disabled={refresh.isPending}>
      <RefreshCw aria-hidden className={cn("size-4", refresh.isPending && "animate-spin")} />
      새로고침
    </Button>
  );
}

/** 연결 기수: 학사 조회 권한이 있으면 학사 기수 패널로 가는 [기수 보기] */
function CohortValue({ cohort }: { cohort: NonNullable<DiscordGuild["cohort"]> }) {
  const access = useQuery(staffAccessQuery);
  const canAcademy = !!access.data && hasPermission(access.data, "academy.bootcamp.read");
  return (
    <span className="flex items-center gap-3">
      {cohortLabel(cohort)}
      {canAcademy ? (
        <Link
          to="/admin/academy/bootcamps"
          search={{ bootcamp: cohort.bootcamp_id, cohort: cohort.id }}
          className="text-body text-primary-text underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
        >
          기수 보기
        </Link>
      ) : null}
    </span>
  );
}

function ConnectionAction({
  linked,
  onConnect,
  onDisconnect,
}: {
  linked: boolean;
  onConnect: () => void;
  onDisconnect: () => void;
}) {
  return linked ? (
    <Button
      variant="outline"
      size="sm"
      className="border-destructive-text text-destructive-text hover:bg-destructive-subtle hover:text-destructive-text"
      onClick={onDisconnect}
    >
      연결 해제
    </Button>
  ) : (
    <Button size="sm" onClick={onConnect}>
      연결
    </Button>
  );
}

function InfoSection({ guild: g }: { guild: DiscordGuild }) {
  return (
    <PanelSection title="서버 정보">
      <div className="flex items-center gap-3 pb-1">
        <GuildAvatar guild={g} />
        <div className="min-w-0">
          <p className="truncate text-body-strong text-foreground">{g.name}</p>
          <p className="flex items-center gap-1 text-caption text-muted-foreground">
            <DiscordIcon aria-hidden className="size-3.5" />
            {g.id}
          </p>
        </div>
      </div>
      <PanelRow label="멤버" help={COUNT_HELP}>
        {g.approximate_member_count === null ? "—" : `${NUMBER.format(g.approximate_member_count)}명`}
      </PanelRow>
      <PanelRow label="접속 중" help={COUNT_HELP}>
        {g.approximate_presence_count === null ? "—" : `${NUMBER.format(g.approximate_presence_count)}명`}
      </PanelRow>
    </PanelSection>
  );
}

/** 연결: 종류 Segmented, 기수면 과정 → 기수 (서버가 이미 있는 기수는 고를 수 없음) */
function ConnectForm({
  guild: g,
  guilds,
  onDone,
}: {
  guild: DiscordGuild;
  guilds: DiscordGuild[];
  onDone: () => void;
}) {
  const id = useId();
  const access = useQuery(staffAccessQuery);
  const connect = useConnectGuild(g.id);
  const [type, setType] = useState<DiscordGuildType>("COHORT");
  const [bootcampId, setBootcampId] = useState("");
  const [cohortId, setCohortId] = useState("");
  const [error, setError] = useState<string | null>(null);

  // 연결 권한이 미치는 기수만 (보관 기수 제외)
  const cohorts = useMemo(() => {
    const a = access.data;
    if (!a) return [];
    return pickableCohorts(a.cohorts).filter((c) => hasPermissionIn(a, "discord.guild.manage", c));
  }, [access.data]);
  // 이미 서버가 있는 기수 → 그 서버 이름 (볼 수 있는 서버만 안다. 나머지는 저장할 때 409)
  const taken = useMemo(
    () => new Map(guilds.filter((x) => x.cohort).map((x) => [x.cohort!.id, x.name] as const)),
    [guilds],
  );
  const bootcamps = useMemo(() => {
    const map = new Map<string, string>();
    for (const c of cohorts) map.set(c.bootcamp_id, c.bootcamp_name);
    return [...map].sort((a, b) => a[1].localeCompare(b[1], "ko"));
  }, [cohorts]);
  const bootcampCohorts = cohorts
    .filter((c) => c.bootcamp_id === bootcampId)
    .sort((a, b) => b.cohort_number - a.cohort_number);
  const globalAllowed =
    !!access.data &&
    (access.data.is_super_admin ||
      access.data.permissions.some((p) => p.code === "discord.guild.manage" && p.is_global));

  const dirty = type !== "COHORT" || !!bootcampId;
  const blocker = useBlocker({
    shouldBlockFn: () => dirty && !connect.isPending,
    enableBeforeUnload: () => dirty,
    withResolver: true,
  });
  const ready = type === "COHORT" ? !!cohortId : globalAllowed;

  const onSubmit = async () => {
    setError(null);
    try {
      await connect.mutateAsync({ guild_type: type, cohort_id: type === "COHORT" ? cohortId : null });
      const cohort = cohorts.find((c) => c.id === cohortId);
      toast.success(
        type === "COHORT" && cohort
          ? `${g.name}을(를) ${cohort.bootcamp_name} ${cohort.cohort_number}기 서버로 연결했어요`
          : `${g.name}을(를) ${GUILD_TYPE_LABELS[type]} 서버로 연결했어요`,
      );
      onDone();
    } catch (e) {
      setError(errorText(e));
    }
  };

  return (
    <form
      aria-label="서버 연결"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        void onSubmit();
      }}
      className="flex min-h-0 flex-1 flex-col"
    >
      <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
        <InfoSection guild={g} />
        <PanelSection title="연결">
          <PanelRow label="종류" help={TYPE_HELP}>
            <Segmented<DiscordGuildType>
              label="종류"
              value={type}
              onChange={(v) => {
                setType(v);
                setError(null);
              }}
              options={GUILD_TYPE_ORDER.map((t) => ({ value: t, label: GUILD_TYPE_LABELS[t] }))}
            />
          </PanelRow>
          {type === "COHORT" ? (
            <>
              <PanelRow label="과정" htmlFor={`${id}-bootcamp`}>
                <Select
                  value={bootcampId}
                  onValueChange={(v) => {
                    setBootcampId(v);
                    setCohortId("");
                  }}
                >
                  <SelectTrigger id={`${id}-bootcamp`} className="font-normal">
                    <SelectValue placeholder="과정을 선택하세요" />
                  </SelectTrigger>
                  <SelectContent>
                    {bootcamps.map(([bid, name]) => (
                      <SelectItem key={bid} value={bid}>
                        {name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </PanelRow>
              <PanelRow label="기수" htmlFor={`${id}-cohort`}>
                <Select value={cohortId} onValueChange={setCohortId} disabled={!bootcampId}>
                  <SelectTrigger id={`${id}-cohort`} className="font-normal">
                    <SelectValue placeholder={bootcampId ? "기수를 선택하세요" : "과정을 먼저 고르세요"} />
                  </SelectTrigger>
                  <SelectContent>
                    {bootcampCohorts.map((c) => (
                      <CohortOption key={c.id} cohort={c} takenBy={taken.get(c.id)} />
                    ))}
                  </SelectContent>
                </Select>
              </PanelRow>
              {cohorts.length === 0 && access.data ? (
                <p className="text-caption text-muted-foreground">연결할 수 있는 기수가 없어요.</p>
              ) : (
                <p className="text-caption text-muted-foreground">
                  다른 서버가 연결된 기수는 고를 수 없어요. 먼저 그 서버의 연결을 해제해 주세요.
                </p>
              )}
            </>
          ) : !globalAllowed ? (
            <Alert variant="warning" title="수료생·취업지원 서버는 전체 범위 권한이 있어야 연결할 수 있어요." />
          ) : null}
        </PanelSection>
        {error ? <Alert variant="error" title={error} /> : null}
      </div>
      <div className="flex justify-end gap-2 border-t border-border px-6 py-3">
        <Button type="button" variant="outline" onClick={onDone}>
          취소
        </Button>
        <Button type="submit" disabled={!ready || connect.isPending}>
          연결
        </Button>
      </div>
      <DiscardDialog blocker={blocker} />
    </form>
  );
}

function CohortOption({ cohort: c, takenBy }: { cohort: StaffCohort; takenBy: string | undefined }) {
  return (
    <SelectItem value={c.id} disabled={!!takenBy}>
      {c.cohort_number}기{takenBy ? ` · ${takenBy} 연결됨` : ""}
    </SelectItem>
  );
}

function DisconnectDialog({ guild: g, onClose }: { guild: DiscordGuild; onClose: () => void }) {
  const disconnect = useDisconnectGuild(g.id);
  const [error, setError] = useState<string | null>(null);
  const target = g.cohort
    ? `${cohortLabel(g.cohort)} 서버`
    : g.guild_type
      ? `${GUILD_TYPE_LABELS[g.guild_type]} 서버`
      : "서버";
  const onConfirm = async () => {
    setError(null);
    try {
      await disconnect.mutateAsync();
      toast.success(`${g.name}의 연결을 해제했어요`);
      onClose();
    } catch (e) {
      setError(errorText(e));
    }
  };
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">연결을 해제할까요?</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {g.name}은(는) 지금 {target}로 연결돼 있어요. 해제하면 이 서버를 대상으로 하는 봇 작업이 실행되지 않아요.
          디스코드 서버 자체와 채널·역할은 그대로 남아요.
        </DialogDescription>
        {error ? <Alert variant="error" title={error} /> : null}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            취소
          </Button>
          <Button variant="destructive" disabled={disconnect.isPending} onClick={() => void onConfirm()}>
            연결 해제
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
