import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

/**
 * 휴가 신청 위저드 값 (V19): 새로고침해도 남도록 sessionStorage에 둔다(멘토링 신청 F30과 같음).
 * 서명 이미지는 저장하지 않고 메모리에만 둔다. 기간·사유가 바뀌면 서명을 지운다(신청서 내용이 바뀜).
 * 다른 사용자·기수의 값이면 버린다(owner). 신청이 끝나면 비운다.
 */
export interface VacationDraft {
  owner: string | null;
  /** 고른 신청 종류. 지금은 휴가 하나 (V19 ③) */
  kind: "VACATION" | null;
  start: string | null;
  end: string | null;
  reason: string;
}

const EMPTY: VacationDraft = { owner: null, kind: null, start: null, end: null, reason: "" };

interface DraftStore extends VacationDraft {
  /** 서명 PNG (data URL). 저장하지 않는다 */
  signature: string | null;
  ensureOwner: (owner: string) => boolean;
  update: (patch: Partial<Pick<VacationDraft, "kind" | "start" | "end" | "reason">>) => void;
  sign: (signature: string | null) => void;
  reset: () => void;
}

export const useVacationDraft = create<DraftStore>()(
  persist(
    (set, get) => ({
      ...EMPTY,
      signature: null,
      ensureOwner: (owner) => {
        if (get().owner === owner) return false;
        set({ ...EMPTY, owner, signature: null });
        return true;
      },
      update: (patch) => {
        const s = get();
        const changed =
          ("start" in patch && patch.start !== s.start) ||
          ("end" in patch && patch.end !== s.end) ||
          ("reason" in patch && patch.reason !== s.reason);
        set({ ...patch, ...(changed ? { signature: null } : {}) });
      },
      sign: (signature) => set({ signature }),
      reset: () => set({ ...EMPTY, owner: get().owner, signature: null }),
    }),
    {
      name: "oz:vacation-apply",
      storage: createJSONStorage(() => sessionStorage),
      partialize: ({ owner, kind, start, end, reason }) => ({ owner, kind, start, end, reason }),
    },
  ),
);
