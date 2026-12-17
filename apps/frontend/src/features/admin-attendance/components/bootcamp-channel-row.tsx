import { useQuery } from "@tanstack/react-query";

import { PanelRow } from "@/components/panel";

import { bootcampChannelQuery, slackChannelsQuery } from "../api";

const HELP = "이 과정의 모든 기수가 함께 쓰는 출결 알림 Slack 채널이에요. 출결 › 출결 설정에서 바꿔요.";

/** 학사 › 과정 패널의 '출결 Slack 알림 채널' 줄 (계획 §1, T19): 보기만, 이름은 봇 채널 목록에서 찾는다 */
export function BootcampChannelRow({ bootcampId }: { bootcampId: string }) {
  const channel = useQuery(bootcampChannelQuery(bootcampId));
  const id = channel.data?.slack_channel_id ?? null;
  const channels = useQuery({ ...slackChannelsQuery, enabled: !!id });
  const name = channels.data?.items.find((c) => c.id === id)?.name;
  return (
    <PanelRow label="출결 Slack 알림 채널" help={HELP}>
      <span className="break-all">
        {channel.isPending
          ? "불러오는 중…"
          : channel.isError
            ? "불러오지 못했어요"
            : id
              ? name
                ? `# ${name}`
                : id
              : "—"}
      </span>
    </PanelRow>
  );
}
