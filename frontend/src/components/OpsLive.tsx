"use client";

// 운영 콘솔 실시간 채널(T-221, common 설계 §5). 작업 큐 상태 이벤트(`x.concierge.crawl_run`)를 받아 작업 목록·상세
// 질의를 다시 읽게 한다 — 이벤트 payload를 데이터로 쓰지 않는다(스냅샷 정본은 각 목록 API). 실시간 채널이 꺼져
// 있으면(설정 없음) 아무것도 하지 않고 기존 polling이 그대로 동작한다.
import { liveReaders, responseError, session } from "@/lib/ops-read";
import { isOpsAccessDenied, OpsLiveBadge, type OpsLiveState, type OpsLiveSubscription, type OpsLogRecord, useOpsLive } from "@kor-travel/ui/ops";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

const CRAWL_RUN_TOPIC = "x.concierge.crawl_run";
const FAILURE_TOPIC = "failure.signature";
// 작업 상태가 바뀌면 다시 읽는 질의(작업 큐 상태·목록·상세·영상 통계·수집 대상).
const RUN_QUERY_ROOTS = new Set(["run-queue", "runs", "run", "run-video-stats", "job-videos", "job-places", "source-targets"]);
// 이벤트가 몰리면 재조회를 한 번으로 묶는다.
const INVALIDATE_DEBOUNCE_MS = 400;
const SNAPSHOT_RETRY_MS = [1_000, 5_000, 15_000, 60_000];

type LiveStatus = { logUrl?: string; state: OpsLiveState; lastEventAt: number | null } | null;
const OpsLiveStatusContext = createContext<LiveStatus>(null);

type Snapshot = { since: string; ledgerId: string | null; topics: string[] };

/** 실시간 구독 시작점. live가 꺼져 있으면 `"disabled"`, 일시 실패는 예외(다시 시도한다). */
async function fetchSnapshot(): Promise<Snapshot | "disabled"> {
  const response = await fetch("/api/v1/admin/ops/capabilities", { cache: "no-store" });
  if (!response.ok) {
    const error = responseError(response);
    if (isOpsAccessDenied(error)) session.invalidate();
    throw error;
  }
  const body = (await response.json()) as {
    data?: { capabilities?: string[]; topics?: string[] };
    meta?: { live_cursor?: string; ledger_id?: string };
  };
  if (!body.data?.capabilities?.includes("live")) return "disabled";
  if (!body.meta?.live_cursor) throw new Error("live_cursor 없음");
  const topics = (body.data.topics ?? []).filter(topic => {
    if (topic === FAILURE_TOPIC) return body.data?.capabilities?.includes("failures");
    if (topic === "log.tail") return body.data?.capabilities?.includes("logs");
    return topic === CRAWL_RUN_TOPIC;
  });
  return { since: body.meta.live_cursor, ledgerId: body.meta.ledger_id ?? null, topics };
}

/** 일시 실패는 1·5·15·60초 간격으로 다시 시도한다. live가 꺼져 있으면 null. 언마운트되면 멈춘다. */
async function snapshotWithRetry(alive: () => boolean): Promise<Snapshot | null> {
  for (let attempt = 0; alive(); attempt += 1) {
    try {
      const next = await fetchSnapshot();
      return next === "disabled" ? null : next;
    } catch (error) {
      if (isOpsAccessDenied(error)) return null;
      const wait = SNAPSHOT_RETRY_MS[Math.min(attempt, SNAPSHOT_RETRY_MS.length - 1)];
      await new Promise((resolve) => setTimeout(resolve, wait));
    }
  }
  return null;
}

export function OpsLiveProvider({ liveUrl, children }: { liveUrl: string | null; children: ReactNode }) {
  const queryClient = useQueryClient();
  // 첫 시작점만 질의로 둔다(일시 실패는 1·5·15·60초 재시도). reset 뒤에는 클라이언트의 `resume`으로 같은 구독을
  // 이어 간다(subs를 갈아끼우지 않는다).
  const snapshotQuery = useQuery({
    queryKey: ["ops-live-snapshot", liveUrl],
    queryFn: async () => {
      const next = await fetchSnapshot();
      return next === "disabled" ? null : next;
    },
    enabled: Boolean(liveUrl),
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
    retry: (_, error) => !isOpsAccessDenied(error),
    retryDelay: (attempt) => SNAPSHOT_RETRY_MS[Math.min(attempt, SNAPSHOT_RETRY_MS.length - 1)],
  });
  const initial = snapshotQuery.data ?? null;
  const [broken, setBroken] = useState(false);
  const alive = useRef(true);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => session.subscribe(() => {
    alive.current = false;
    if (timer.current !== null) clearTimeout(timer.current);
    setBroken(true);
  }), []);

  const invalidateRuns = useCallback(() => {
    if (timer.current !== null) return;
    timer.current = setTimeout(() => {
      timer.current = null;
      void queryClient.invalidateQueries({ predicate: (q) => RUN_QUERY_ROOTS.has(String(q.queryKey[0])) });
    }, INVALIDATE_DEBOUNCE_MS);
  }, [queryClient]);

  const invalidateFailures = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ["ops", "failures"] });
  }, [queryClient]);

  // 처음 연결하거나 원장이 바뀌면 새 시작점과 REST 목록 사이의 변화도 읽는다.
  const startedAt = snapshotQuery.dataUpdatedAt;
  useEffect(() => {
    if (!initial || broken) return;
    if (initial.topics.includes(CRAWL_RUN_TOPIC)) invalidateRuns();
    if (initial.topics.includes(FAILURE_TOPIC)) invalidateFailures();
  }, [initial, broken, startedAt, invalidateRuns, invalidateFailures]);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      if (timer.current !== null) clearTimeout(timer.current);
      timer.current = null;
    };
  }, []);

  const subs = useMemo<OpsLiveSubscription[]>(
    () => {
      if (!initial) return [];
      const { since, ledgerId } = initial;
      return [
        ...(initial.topics.includes(CRAWL_RUN_TOPIC) ? [{ name: "crawl-runs", topic: CRAWL_RUN_TOPIC, since, ledgerId }] : []),
        ...(initial.topics.includes(FAILURE_TOPIC) ? [{ name: "failures", topic: FAILURE_TOPIC, since, ledgerId }] : []),
      ];
    },
    [initial],
  );

  const live = useOpsLive({
    url: liveUrl ?? "",
    enabled: Boolean(liveUrl && subs.length && !broken),
    ...liveReaders,
    subs,
    onDenied: () => { setBroken(true); session.invalidate(); },
    onEvent: (_name, event) => {
      if (event.topic === CRAWL_RUN_TOPIC) invalidateRuns();
      if (event.topic === FAILURE_TOPIC) invalidateFailures();
    },
    onReset: (name, reason, resume) => {
      // 구독 자체가 거절됐다(`error:*`) — 다시 붙어도 같으니 멈추고 기존 polling에 맡긴다.
      if (reason.startsWith("error:")) {
        setBroken(true);
        return;
      }
      // 재개 창 초과·원장 교체: 새 시작점으로 같은 구독을 이어 가고 목록을 다시 읽는다.
      void snapshotWithRetry(() => alive.current).then((next) => {
        if (!alive.current) return;
        const topic = subs.find(sub => sub.name === name)?.topic;
        if (!next || !topic || !next.topics.includes(topic)) {
          setBroken(true);
          return;
        }
        resume(next.since, next.ledgerId);
        if (topic === CRAWL_RUN_TOPIC) invalidateRuns();
        if (topic === FAILURE_TOPIC) invalidateFailures();
      });
    },
  });

  const status = useMemo<LiveStatus>(
    () => (liveUrl && initial?.topics.length && !broken ? {
      state: live.state, lastEventAt: live.lastEventAt,
      logUrl: initial.topics.includes("log.tail") ? liveUrl : undefined,
    } : null),
    [liveUrl, initial, broken, live.state, live.lastEventAt],
  );
  return <OpsLiveStatusContext.Provider value={status}>{children}</OpsLiveStatusContext.Provider>;
}

export function useLogConnection() {
  const url = useContext(OpsLiveStatusContext)?.logUrl;
  return url ? { url, ...liveReaders, accept: (row: OpsLogRecord) => !row.run_id, onDenied: session.invalidate } : undefined;
}

/** 연결 상태 배지(`live`·`reconnecting`·`polling`·`offline`). 실시간 채널이 꺼져 있으면 그리지 않는다. */
export function OpsLiveIndicator({ className }: { className?: string }) {
  const status = useContext(OpsLiveStatusContext);
  if (!status) return null;
  return <OpsLiveBadge state={status.state} lastUpdatedAt={status.lastEventAt} className={className} />;
}
