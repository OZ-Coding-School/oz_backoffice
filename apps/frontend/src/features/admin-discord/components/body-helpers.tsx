import { useQuery } from "@tanstack/react-query";
import { CalendarDays, Hash, Search, ShieldUser } from "lucide-react";
import { Popover as PopoverPrimitive } from "radix-ui";
import { useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission, staffAccessQuery } from "@/features/staff/api";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { channelsQuery, cohortLabel, guildsQuery, rolesQuery, type DiscordGuild } from "../api";
import {
  DATE_FORMAT_PRESETS,
  dateExample,
  dateFormatError,
  dateToken,
  defaultGuild,
  DEFAULT_DATE_FORMAT,
  mentionError,
  mentionToken,
  offsetError,
  type DateCalc,
  type MentionKind,
} from "../body-helpers";

const CUSTOM = "__custom__";
const CALC_MODES = [
  { value: "none", label: "그대로" },
  { value: "offset", label: "날짜 계산" },
  { value: "dday", label: "D-day" },
] as const;
const SIGNS = [
  { value: "+", label: "더하기" },
  { value: "-", label: "빼기" },
] as const;
const UNITS = [
  { value: "일", label: "일" },
  { value: "주", label: "주" },
] as const;

const chipClass = (user: boolean) =>
  cn(
    "inline-flex items-center gap-1 rounded-md px-2 py-1 text-caption ring-1 outline-none ring-inset focus-visible:ring-2 focus-visible:ring-ring",
    user
      ? "bg-info/12 text-info-text ring-info/30 hover:bg-info/20"
      : "bg-primary/10 text-primary-text ring-primary/25 hover:bg-primary/18",
  );

function HelperPopover({
  trigger,
  label,
  open,
  onOpenChange,
  children,
}: {
  trigger: ReactNode;
  label: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  children: ReactNode;
}) {
  return (
    <PopoverPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <PopoverPrimitive.Trigger asChild>{trigger}</PopoverPrimitive.Trigger>
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content
          align="start"
          sideOffset={6}
          aria-label={label}
          // 넣은 뒤에는 본문 입력칸으로 커서를 돌려준다
          onCloseAutoFocus={(e) => e.preventDefault()}
          className="z-50 flex w-96 flex-col gap-3 rounded-2xl border border-border bg-popover p-4 text-popover-foreground shadow-lg outline-none"
        >
          {children}
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-caption-strong text-muted-foreground">{label}</span>
      {children}
    </div>
  );
}

/**
 * 날짜 변수 칩 (F124): 누르면 작은 창에서 형식·계산(또는 D-day)을 고르고, 넣을 글자와 예시를 보고 [넣기].
 */
export function DateVariableChip({
  name,
  title,
  user = false,
  onInsert,
}: {
  name: string;
  title?: string;
  user?: boolean;
  onInsert: (text: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [preset, setPreset] = useState<string>(DEFAULT_DATE_FORMAT);
  const [custom, setCustom] = useState("");
  const [mode, setMode] = useState<DateCalc["mode"]>("none");
  const [sign, setSign] = useState<"+" | "-">("+");
  const [n, setN] = useState("1");
  const [unit, setUnit] = useState<"일" | "주">("주");
  const [today] = useState(() => formatKst(new Date(), "yyyy-MM-dd"));

  const fmt = preset === CUSTOM ? custom : preset;
  const calc: DateCalc = mode === "offset" ? { mode, sign, n: Number(n), unit } : { mode };
  const error = (mode === "dday" ? null : dateFormatError(fmt)) ?? offsetError(calc);
  const token = dateToken(name, fmt.trim(), calc);

  const reset = () => {
    setPreset(DEFAULT_DATE_FORMAT);
    setCustom("");
    setMode("none");
    setSign("+");
    setN("1");
    setUnit("주");
  };

  return (
    <HelperPopover
      label={`${name} 넣기`}
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) reset();
      }}
      trigger={
        <button type="button" title={title} aria-label={`${name} 넣기`} className={chipClass(user)}>
          <CalendarDays aria-hidden className="size-3.5" />
          {`{${name}}`}
        </button>
      }
    >
      <p className="text-body-strong text-foreground">{`{${name}}`} 넣기</p>
      <Field label="계산">
        <Segmented label="계산" value={mode} onChange={setMode} options={CALC_MODES} />
      </Field>
      {mode === "offset" ? (
        <div className="flex items-center gap-2">
          <Input
            type="number"
            aria-label="며칠·몇 주"
            min={1}
            max={999}
            value={n}
            onChange={(e) => setN(e.target.value)}
            className="w-16"
          />
          <Segmented label="단위" value={unit} onChange={setUnit} options={UNITS} className="w-24" />
          <Segmented label="더하기·빼기" value={sign} onChange={setSign} options={SIGNS} className="flex-1" />
        </div>
      ) : null}
      {mode === "dday" ? (
        <p className="text-caption text-muted-foreground">그날까지 남은 날을 D-30처럼 보여요. 형식은 쓰지 않아요.</p>
      ) : (
        <Field label="형식">
          <div role="radiogroup" aria-label="형식" className="flex flex-wrap gap-1.5">
            {[...DATE_FORMAT_PRESETS, CUSTOM].map((p) => (
              <button
                key={p}
                type="button"
                role="radio"
                aria-checked={preset === p}
                onClick={() => setPreset(p)}
                className={cn(
                  "rounded-full border px-2.5 py-0.5 text-caption outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  preset === p
                    ? "border-primary/50 bg-sidebar-accent text-caption-strong text-sidebar-accent-foreground"
                    : "border-border text-foreground hover:bg-sidebar-accent",
                )}
              >
                {p === CUSTOM ? "직접 입력" : p === DEFAULT_DATE_FORMAT ? `${p} (기본)` : p}
              </button>
            ))}
          </div>
          {preset === CUSTOM ? (
            <>
              <Input
                aria-label="날짜 형식"
                value={custom}
                placeholder="예: YY.M.D 요일요일"
                onChange={(e) => setCustom(e.target.value)}
              />
              <p className="text-caption text-muted-foreground">
                YYYY·YY 연도, MM·M 월, DD·D 일, 요일요일(금요일)·요일(금)
              </p>
            </>
          ) : null}
        </Field>
      )}
      <div className="flex flex-col gap-1 rounded-lg bg-muted/60 px-3 py-2">
        <span className="flex items-baseline justify-between gap-2">
          <span className="text-caption text-muted-foreground">넣을 글자</span>
          <code aria-label="넣을 글자" className="truncate font-mono text-caption-strong text-primary-text">
            {token}
          </code>
        </span>
        <span className="flex items-baseline justify-between gap-2">
          <span className="text-caption text-muted-foreground">오늘이 {name}이면</span>
          <span aria-label="예시" className="text-caption-strong text-foreground">
            {error ? "—" : dateExample(today, fmt.trim(), calc)}
          </span>
        </span>
      </div>
      {error ? <p className="text-caption text-destructive-text">{error}</p> : null}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" size="sm" onClick={() => setOpen(false)}>
          취소
        </Button>
        <Button
          type="button"
          size="sm"
          disabled={!!error}
          onClick={() => {
            onInsert(token);
            setOpen(false);
          }}
        >
          넣기
        </Button>
      </div>
    </HelperPopover>
  );
}

const guildName = (g: DiscordGuild) => (g.cohort ? `${cohortLabel(g.cohort)} · ${g.name}` : g.name);

/**
 * 역할·채널 멘션 칩 (F124): 서버를 골라 그 서버의 역할·채널에서 고르거나 이름을 직접 입력한다.
 * 서버 조회 권한이 없으면 직접 입력만.
 */
export function MentionChip({
  kind,
  cohortId,
  bootcampId,
  onInsert,
}: {
  kind: MentionKind;
  cohortId: string | null;
  bootcampId: string | null;
  onInsert: (text: string) => void;
}) {
  const label = kind === "role" ? "역할 멘션" : "채널 멘션";
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [touched, setTouched] = useState(false);
  const error = mentionError(name);
  const access = useQuery(staffAccessQuery);
  const canBrowse = !!access.data && hasPermission(access.data, "discord.guild.read");
  const Icon = kind === "role" ? ShieldUser : Hash;

  const insert = (value: string) => {
    onInsert(mentionToken(kind, value));
    setOpen(false);
  };

  return (
    <HelperPopover
      label={`${label} 넣기`}
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) {
          setName("");
          setTouched(false);
        }
      }}
      trigger={
        <button type="button" aria-label={`${label} 넣기`} className={chipClass(false)}>
          <Icon aria-hidden className="size-3.5" />
          {kind === "role" ? "@역할" : "#채널"}
        </button>
      }
    >
      <p className="text-body-strong text-foreground">{label} 넣기</p>
      {canBrowse && open ? (
        <GuildItems kind={kind} cohortId={cohortId} bootcampId={bootcampId} onPick={insert} />
      ) : null}
      <Field label={canBrowse ? "목록에 없으면 이름 직접 입력" : "이름 입력"}>
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            // 바깥 템플릿 폼까지 제출되지 않게
            e.preventDefault();
            e.stopPropagation();
            setTouched(true);
            if (!error) insert(name);
          }}
        >
          <Input
            aria-label={kind === "role" ? "역할 이름" : "채널 이름"}
            value={name}
            placeholder={kind === "role" ? "예: AH 3기" : "예: 공지사항"}
            onChange={(e) => setName(e.target.value)}
            aria-invalid={touched && !!error}
            className="flex-1"
          />
          <Button type="submit" size="sm" variant="outline" className="h-9">
            넣기
          </Button>
        </form>
        {touched && error ? <p className="text-caption text-destructive-text">{error}</p> : null}
      </Field>
      <p className="text-caption text-muted-foreground">
        보낼 때 받는 서버에서 같은 이름의 {kind === "role" ? "역할" : "채널"}을 찾아 멘션해요. 없으면 글자로 나가요.
      </p>
    </HelperPopover>
  );
}

function GuildItems({
  kind,
  cohortId,
  bootcampId,
  onPick,
}: {
  kind: MentionKind;
  cohortId: string | null;
  bootcampId: string | null;
  onPick: (name: string) => void;
}) {
  const guilds = useQuery(guildsQuery);
  const [picked, setPicked] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const list = guilds.data ?? [];
  const guild = list.find((g) => g.id === picked) ?? defaultGuild(list, cohortId, bootcampId);

  if (guilds.isPending) {
    return (
      <div className="flex justify-center py-4">
        <Spinner />
      </div>
    );
  }
  if (!guild) return <p className="text-caption text-muted-foreground">봇이 들어간 서버가 없어요.</p>;

  return (
    <Field label="서버에서 고르기">
      <Select value={guild.id} onValueChange={setPicked}>
        <SelectTrigger aria-label="서버">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {list.map((g) => (
            <SelectItem key={g.id} value={g.id}>
              {guildName(g)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <label className="flex items-center gap-2 rounded-md border border-input bg-background px-2.5 py-1.5 focus-within:ring-2 focus-within:ring-ring">
        <Search aria-hidden className="size-4 shrink-0 text-muted-foreground" />
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={kind === "role" ? "역할 검색" : "채널 검색"}
          aria-label={kind === "role" ? "역할 검색" : "채널 검색"}
          className="min-w-0 flex-1 bg-transparent text-body text-foreground outline-none placeholder:text-muted-foreground"
        />
      </label>
      {kind === "role" ? (
        <RoleList guildId={guild.id} q={q} onPick={onPick} />
      ) : (
        <ChannelList guildId={guild.id} q={q} onPick={onPick} />
      )}
    </Field>
  );
}

function ItemList({
  label,
  loading,
  failed,
  children,
  empty,
}: {
  label: string;
  loading: boolean;
  failed: boolean;
  children: ReactNode[];
  empty: string;
}) {
  return (
    <ul aria-label={label} className="flex max-h-52 flex-col overflow-y-auto rounded-md border border-border p-1">
      {loading ? (
        <li className="flex justify-center py-3">
          <Spinner />
        </li>
      ) : failed ? (
        <li className="px-2 py-3 text-center text-caption text-muted-foreground">서버에서 목록을 읽지 못했어요.</li>
      ) : children.length ? (
        children
      ) : (
        <li className="px-2 py-3 text-center text-caption text-muted-foreground">{empty}</li>
      )}
    </ul>
  );
}

const itemClass =
  "flex w-full items-center gap-2 rounded-sm px-2 py-1.5 text-left text-body text-foreground outline-none hover:bg-sidebar-accent focus-visible:bg-sidebar-accent";

function RoleList({ guildId, q, onPick }: { guildId: string; q: string; onPick: (name: string) => void }) {
  const roles = useQuery(rolesQuery(guildId));
  const term = q.trim().toLowerCase();
  const items = (roles.data ?? []).filter((r) => !r.is_everyone && r.name.toLowerCase().includes(term));
  return (
    <ItemList label="역할" loading={roles.isPending} failed={roles.isError} empty="맞는 역할이 없어요.">
      {items.map((r) => (
        <li key={r.id}>
          <button type="button" className={itemClass} onClick={() => onPick(r.name)}>
            <span
              aria-hidden
              className="size-3 shrink-0 rounded-full border border-border"
              // 디스코드 역할 색 (외부 값이라 토큰이 없다)
              style={r.color ? { backgroundColor: r.color } : undefined}
            />
            <span className="min-w-0 flex-1 truncate">{r.name}</span>
          </button>
        </li>
      ))}
    </ItemList>
  );
}

function ChannelList({ guildId, q, onPick }: { guildId: string; q: string; onPick: (name: string) => void }) {
  const tree = useQuery(channelsQuery(guildId));
  const term = q.trim().toLowerCase();
  const groups = [
    ...(tree.data?.uncategorized.length ? [{ id: "none", name: null, channels: tree.data.uncategorized }] : []),
    ...(tree.data?.categories ?? []),
  ]
    .map((c) => ({ ...c, channels: c.channels.filter((ch) => ch.name.toLowerCase().includes(term)) }))
    .filter((c) => c.channels.length);
  return (
    <ItemList label="채널" loading={tree.isPending} failed={tree.isError} empty="맞는 채널이 없어요.">
      {groups.map((c) => (
        <li key={c.id}>
          {c.name ? (
            <p className="px-2 pt-2 pb-0.5 text-caption-strong text-muted-foreground uppercase">{c.name}</p>
          ) : null}
          <ul>
            {c.channels.map((ch) => (
              <li key={ch.id}>
                <button type="button" className={itemClass} onClick={() => onPick(ch.name)}>
                  <Hash aria-hidden className="size-4 shrink-0 text-muted-foreground" />
                  <span className="min-w-0 flex-1 truncate">{ch.name}</span>
                </button>
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ItemList>
  );
}
