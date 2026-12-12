"use client";

// 운영 콘솔 실시간 채널(T-221, common 설계 §5). 작업 큐 상태 이벤트(`x.concierge.crawl_run`)를 받아 작업 목록·상세
// 질의를 다시 읽게 한다 — 이벤트 payload를 데이터로 쓰지 않는다(스냅샷 정본은 각 목록 API). 실시간 채널이 꺼져
// 있으면(설정 없음) 아무것도 하지 않고 기존 polling이 그대로 동작한다.
import { OpsLiveBadge, type OpsLiveState, type OpsLiveSubscription, useOpsLive } from "@kor-travel/ui/ops";
import { useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";

const CRAWL_RUN_TOPIC = "x.concierge.crawl_run";
// 작업 상태가 바뀌면 다시 읽는 질의(작업 목록·작업 상세·작업 영상 통계).
const RUN_QUERY_ROOTS = new Set(["runs", "run", "run-video-stats", "job-videos", "job-places"]);

type LiveStatus = { state: OpsLiveState; lastEventAt: number | null } | null;
const OpsLiveStatusContext = createContext<LiveStatus>(null);

type Snapshot = { since: string; ledgerId: string | null };

async function fetchSnapshot(): Promise<Snapshot | null> {
  const response = await fetch("/api/v1/admin/ops/capabilities", { cache: "no-store" });
  if (!response.ok) return null;
  const body = (await response.json()) as {
    data?: { capabilities?: string[] };
    meta?: { live_cursor?: string; ledger_id?: string };
  };
  if (!body.data?.capabilities?.includes("live") || !body.meta?.live_cursor) return null;
  return { since: body.meta.live_cursor, ledgerId: body.meta.ledger_id ?? null };
}

async function fetchTicket(): Promise<string> {
  const response = await fetch("/api/ops/live-ticket", { method: "POST", cache: "no-store" });
  if (!response.ok) throw new Error(`ticket ${response.status}`);
  const body = (await response.json()) as { data?: { ticket?: string } };
  if (!body.data?.ticket) throw new Error("ticket 없음");
  return body.data.ticket;
}

async function poll(subsParam: string) {
  const response = await fetch(`/api/v1/admin/ops/live/events?subs=${encodeURIComponent(subsParam)}`, {
    cache: "no-store",
  });
  if (!response.ok) throw new Error(`poll ${response.status}`);
  return (await response.json()).data;
}

export function OpsLiveProvider({ liveUrl, children }: { liveUrl: string | null; children: ReactNode }) {
  const queryClient = useQueryClient();
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);

  const refreshSnapshot = useCallback(() => {
    if (!liveUrl) return;
    fetchSnapshot()
      .then((next) => {
        setSnapshot(next);
        // 구독 시작점 이전의 변화를 놓치지 않게 목록을 한 번 다시 읽는다.
        if (next) void queryClient.invalidateQueries({ predicate: (q) => RUN_QUERY_ROOTS.has(String(q.queryKey[0])) });
      })
      .catch(() => setSnapshot(null));
  }, [liveUrl, queryClient]);

  useEffect(() => {
    refreshSnapshot();
  }, [refreshSnapshot]);

  const subs = useMemo<OpsLiveSubscription[]>(
    () => (snapshot ? [{ name: "crawl-runs", topic: CRAWL_RUN_TOPIC, since: snapshot.since, ledgerId: snapshot.ledgerId }] : []),
    [snapshot],
  );

  const live = useOpsLive({
    url: liveUrl ?? "",
    enabled: Boolean(liveUrl && snapshot),
    getTicket: fetchTicket,
    subs,
    poll,
    onEvent: (_name, event) => {
      if (event.topic !== CRAWL_RUN_TOPIC) return;
      void queryClient.invalidateQueries({ predicate: (q) => RUN_QUERY_ROOTS.has(String(q.queryKey[0])) });
    },
    // 재개 창(24시간)을 넘었거나 원장이 바뀌었다 — 새 시작점을 받고 목록을 다시 읽는다.
    onReset: () => refreshSnapshot(),
  });

  const status = useMemo<LiveStatus>(
    () => (liveUrl && snapshot ? { state: live.state, lastEventAt: live.lastEventAt } : null),
    [liveUrl, snapshot, live.state, live.lastEventAt],
  );
  return <OpsLiveStatusContext.Provider value={status}>{children}</OpsLiveStatusContext.Provider>;
}

/** 연결 상태 배지(`live`·`reconnecting`·`polling`·`offline`). 실시간 채널이 꺼져 있으면 그리지 않는다. */
export function OpsLiveIndicator({ className }: { className?: string }) {
  const status = useContext(OpsLiveStatusContext);
  if (!status) return null;
  return <OpsLiveBadge state={status.state} lastUpdatedAt={status.lastEventAt} className={className} />;
}
