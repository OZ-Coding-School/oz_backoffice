import { useQuery } from "@tanstack/react-query";
import { Check, ChevronDown, Hash, Lock, Search } from "lucide-react";
import { Popover as PopoverPrimitive } from "radix-ui";
import { useState } from "react";

import { ApiError } from "@/api/errors";
import { Badge } from "@/components/ui/badge";
import { Spinner } from "@/components/ui/spinner";
import { cn } from "@/lib/utils";

import { slackChannelsQuery, type SlackChannel } from "../api";

/**
 * Slack 채널 고르기 (T65): 봇이 들어간 채널만 검색해 고르고, 이름 규칙(T27)과 같은 채널을 맨 위 '추천'에.
 * 찾는 채널이 없으면 봇을 초대하라고 안내한다.
 */
export function ChannelPicker({
  label,
  value,
  suggestion,
  onChange,
  disabled,
}: {
  label: string;
  value: string | null;
  suggestion: string | null | undefined;
  onChange: (id: string) => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const channels = useQuery(slackChannelsQuery);
  const joined = (channels.data?.items ?? []).filter((c) => c.is_member);
  const selected = channels.data?.items.find((c) => c.id === value);
  const term = q.trim().toLowerCase();
  const shown = term ? joined.filter((c) => c.name.toLowerCase().includes(term)) : joined;
  const recommended = shown.filter((c) => c.name === suggestion);
  const others = shown.filter((c) => c.name !== suggestion).sort((a, b) => a.name.localeCompare(b.name));
  const notConfigured = channels.error instanceof ApiError && channels.error.code === "slack_not_configured";

  const pick = (c: SlackChannel) => {
    onChange(c.id);
    setOpen(false);
    setQ("");
  };

  return (
    <PopoverPrimitive.Root open={open} onOpenChange={setOpen}>
      <PopoverPrimitive.Trigger
        type="button"
        aria-label={label}
        disabled={disabled}
        className="flex h-9 w-60 items-center gap-2 rounded-md border border-input bg-card px-3 text-left text-body outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-60"
      >
        {value ? (
          <>
            <ChannelMark channel={selected} />
            <span className="min-w-0 flex-1 truncate text-foreground">{selected?.name ?? value}</span>
          </>
        ) : (
          <span className="flex-1 text-muted-foreground">채널을 골라 주세요</span>
        )}
        <ChevronDown aria-hidden className="size-4 shrink-0 text-muted-foreground" />
      </PopoverPrimitive.Trigger>
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content
          align="start"
          sideOffset={6}
          className="z-50 flex w-80 flex-col overflow-hidden rounded-lg border border-border bg-card shadow-lg"
        >
          <label className="flex items-center gap-2 border-b border-border px-3 py-2.5">
            <Search aria-hidden className="size-4 text-muted-foreground" />
            <input
              autoFocus
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="채널 이름 검색"
              aria-label={`${label} 검색`}
              className="min-w-0 flex-1 bg-transparent text-body text-foreground outline-none placeholder:text-muted-foreground"
            />
            <span className="shrink-0 text-caption text-muted-foreground">봇이 들어간 채널만</span>
          </label>
          <div className="max-h-72 overflow-y-auto py-1" role="listbox" aria-label={`${label} 목록`}>
            {channels.isPending ? (
              <div className="flex justify-center py-6">
                <Spinner />
              </div>
            ) : notConfigured ? (
              <p className="px-3 py-6 text-center text-body-sm text-muted-foreground">Slack 봇이 연결되지 않았어요.</p>
            ) : channels.isError ? (
              <p className="px-3 py-6 text-center text-body-sm text-muted-foreground">채널 목록을 불러오지 못했어요.</p>
            ) : shown.length === 0 ? (
              <p className="px-3 py-6 text-center text-body-sm text-muted-foreground">
                {term ? "찾는 채널이 없어요." : "봇이 들어간 채널이 없어요."}
              </p>
            ) : (
              <>
                {recommended.length ? <Group title="추천 · 정해진 이름" /> : null}
                {recommended.map((c) => (
                  <Item key={c.id} channel={c} selected={c.id === value} recommended onPick={pick} />
                ))}
                {others.length ? <Group title="봇이 들어간 채널" /> : null}
                {others.map((c) => (
                  <Item key={c.id} channel={c} selected={c.id === value} onPick={pick} />
                ))}
              </>
            )}
          </div>
          <div className="flex flex-col gap-0.5 bg-muted px-3 py-2.5">
            <span className="text-caption-strong text-foreground">찾는 채널이 없나요?</span>
            <span className="text-caption text-muted-foreground">
              그 채널에서 봇을 초대(/invite)한 뒤 다시 열어 주세요.
            </span>
          </div>
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  );
}

function Group({ title }: { title: string }) {
  return <p className="px-3 pt-2 pb-1 text-caption-strong text-muted-foreground">{title}</p>;
}

function Item({
  channel,
  selected,
  recommended,
  onPick,
}: {
  channel: SlackChannel;
  selected: boolean;
  recommended?: boolean;
  onPick: (c: SlackChannel) => void;
}) {
  return (
    <button
      type="button"
      role="option"
      aria-selected={selected}
      onClick={() => onPick(channel)}
      className={cn(
        "flex w-full items-center gap-2 px-3 py-2 text-left text-body outline-none hover:bg-accent focus-visible:bg-accent",
        selected && "bg-sidebar-accent text-sidebar-accent-foreground",
      )}
    >
      <ChannelMark channel={channel} />
      <span className="min-w-0 flex-1 truncate">{channel.name}</span>
      {recommended ? <Badge variant="primary">추천</Badge> : null}
      {selected ? <Check aria-hidden className="size-4 text-primary-text" /> : null}
    </button>
  );
}

function ChannelMark({ channel }: { channel: SlackChannel | undefined }) {
  const Icon = channel?.is_private ? Lock : Hash;
  return <Icon aria-hidden className="size-3.5 shrink-0 text-muted-foreground" />;
}
