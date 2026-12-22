"use client";

// 운영 콘솔 실시간 채널(T-221, common 설계 §5). 작업 큐 상태 이벤트(`x.concierge.crawl_run`)를 받아 작업 목록·상세
// 질의를 다시 읽게 한다 — 이벤트 payload를 데이터로 쓰지 않는다(스냅샷 정본은 각 목록 API). 실시간 채널이 꺼져
// 있으면(설정 없음) 아무것도 하지 않고 기존 polling이 그대로 동작한다.
import { accessKey, liveReaders, readAccess, readOps, session, type Access } from "@/lib/ops-read";
import { createOpsRefreshQueue, isOpsAccessDenied, OpsLiveBadge, type OpsCapabilities, type OpsMeta, type OpsLiveState, type OpsLiveSubscription, type OpsLogRecord, useOpsLive, useOpsQuery } from "@kor-travel/ui/ops";
import { useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useEffectEvent, useMemo, useRef, useState } from "react";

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

type Verified = { key: string; data: Access; meta: OpsMeta };
const LiveSessionContext = createContext<(value: Verified | null) => void>(() => {});

export function useLiveSession() {
  return useContext(LiveSessionContext);
}

// null이면 실시간 권한이 없고, undefined면 권한은 있으나 원장 위치만 아직 없다.
function snapshot(body: { data: OpsCapabilities; meta: OpsMeta }): Snapshot | null | undefined {
  const capabilities = new Set(body.data?.capabilities);
  if (!capabilities.has("live")) return null;
  if (!body.meta?.live_cursor) return undefined;
  const topics = (body.data.topics ?? []).filter(topic => {
    if (topic === FAILURE_TOPIC) return capabilities.has("failures");
    if (topic === "log.tail") return capabilities.has("logs");
    return topic === CRAWL_RUN_TOPIC;
  });
  return { since: body.meta.live_cursor, ledgerId: body.meta.ledger_id ?? null, topics };
}

/** 일시 실패는 1·5·15·60초 간격으로 다시 시도한다. live가 꺼져 있으면 null. 언마운트되면 멈춘다. */
async function snapshotWithRetry(signal: AbortSignal, verified?: Verified): Promise<Snapshot | null> {
  for (let attempt = 0; !signal.aborted; attempt += 1) {
    try {
      const request = AbortSignal.any([signal, AbortSignal.timeout(10_000)]);
      let body: { data: OpsCapabilities; meta: OpsMeta };
      if (verified) {
        const next = await readAccess(request, verified.data.revision);
        request.throwIfAborted();
        if (!next || accessKey(next.access) !== verified.key) {
          session.invalidate();
          return null;
        }
        body = { data: next.access, meta: next.meta };
      } else {
        body = await readOps<OpsCapabilities>("/capabilities", request);
      }
      const position = snapshot(body);
      if (position === undefined) throw new Error("live_cursor 없음");
      return position;
    } catch (error) {
      if (signal.aborted) return null;
      if (isOpsAccessDenied(error)) {
        session.invalidate();
        return null;
      }
      const wait = SNAPSHOT_RETRY_MS[Math.min(attempt, SNAPSHOT_RETRY_MS.length - 1)];
      await new Promise<void>(resolve => {
        const timer = setTimeout(done, wait);
        function done() {
          clearTimeout(timer);
          signal.removeEventListener("abort", done);
          resolve();
        }
        signal.addEventListener("abort", done, { once: true });
      });
    }
  }
  return null;
}

export function OpsLiveProvider({ liveUrl, children }: { liveUrl: string | null; children: ReactNode }) {
  const queryClient = useQueryClient();
  // undefined는 셸 최초 진입, null은 세션 무효화 후 명시적인 재검증을 기다리는 상태다.
  const [verifiedStart, setVerifiedStart] = useState<(Snapshot & { key: string }) | null>();
  const refresh = useRef(new Map<string, ReturnType<typeof createOpsRefreshQueue>>());
  const active = useRef<{ verified?: Verified; controller: AbortController } | null>(null);
  const stop = useCallback(() => {
    active.current?.controller.abort();
    active.current = null;
    for (const queue of refresh.current.values()) queue.dispose();
    refresh.current.clear();
  }, []);

  // 운영 화면에서는 방금 검증한 권한 응답의 위치를 사용한다. 같은 세션의 포커스 확인은 연결을 끊지 않는다.
  const renew = useCallback((verified: Verified | null) => {
    if (verified && verified.key === active.current?.verified?.key) return;
    stop();
    const next = liveUrl && verified ? snapshot(verified) : null;
    if (!verified || next === null) {
      setVerifiedStart(null);
      return;
    }
    const controller = new AbortController();
    active.current = { verified, controller };
    setVerifiedStart(next ? { ...next, key: verified.key } : null);
    // 권한은 유효해도 원장 위치가 일시적으로 없을 수 있다. 같은 세션·권한에서만 복구한다.
    if (!next) void snapshotWithRetry(controller.signal, verified).then(position => {
      if (!controller.signal.aborted && position) setVerifiedStart({ ...position, key: verified.key });
    });
  }, [liveUrl, stop]);

  // 작업 큐처럼 OpsAccess가 없는 화면도 최초 연결한다. 검증된 세션으로 바뀌면 이 조회를 폐기한다.
  const bootstrap = useOpsQuery(["ops-live", liveUrl], async signal => {
    const controller = new AbortController();
    if (active.current?.verified) return null;
    active.current = { controller };
    const next = await snapshotWithRetry(AbortSignal.any([signal, controller.signal]));
    return next ? { ...next, key: "" } : null;
  }, { enabled: Boolean(liveUrl) && verifiedStart === undefined });
  const initial = verifiedStart === undefined ? bootstrap.data : verifiedStart;

  const onOpsSession = useEffectEvent(() => renew(null));
  useEffect(() => {
    const unsubscribe = session.subscribe(() => onOpsSession());
    return () => { unsubscribe(); stop(); };
  }, [stop]);

  const invalidate = useCallback((topic: string) => {
    let queue = refresh.current.get(topic);
    if (!queue) {
      const query = topic === FAILURE_TOPIC ? { queryKey: ["ops", "failures"] } : {
        predicate: (q: { queryKey: readonly unknown[] }) => RUN_QUERY_ROOTS.has(String(q.queryKey[0])),
      };
      queue = createOpsRefreshQueue(
        () => queryClient.invalidateQueries(query),
        INVALIDATE_DEBOUNCE_MS,
        () => { /* 조회 오류는 각 화면의 Query 상태로 표시한다. */ },
      );
      refresh.current.set(topic, queue);
    }
    queue.schedule();
  }, [queryClient]);
  const invalidateRuns = useCallback(() => invalidate(CRAWL_RUN_TOPIC), [invalidate]);
  const invalidateFailures = useCallback(() => invalidate(FAILURE_TOPIC), [invalidate]);

  // 처음 연결하거나 원장이 바뀌면 새 시작점과 REST 목록 사이의 변화도 읽는다.
  useEffect(() => {
    if (!initial) return;
    if (initial.topics.includes(CRAWL_RUN_TOPIC)) invalidateRuns();
    if (initial.topics.includes(FAILURE_TOPIC)) invalidateFailures();
  }, [initial, invalidateRuns, invalidateFailures]);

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
    enabled: Boolean(liveUrl && subs.length),
    sessionKey: initial?.key,
    ...liveReaders,
    subs,
    onDenied: session.invalidate,
    onEvent: (_name, event) => {
      if (event.topic === CRAWL_RUN_TOPIC) invalidateRuns();
      if (event.topic === FAILURE_TOPIC) invalidateFailures();
    },
    onReset: (name, reason, resume) => {
      // 구독 자체가 거절됐다(`error:*`) — 다시 붙어도 같으니 멈추고 기존 polling에 맡긴다.
      if (reason.startsWith("error:")) {
        renew(null);
        return;
      }
      // 재개 창 초과·원장 교체: 새 시작점으로 같은 구독을 이어 가고 목록을 다시 읽는다.
      const signal = active.current?.controller.signal;
      if (!signal || signal.aborted) return;
      void snapshotWithRetry(signal, active.current?.verified).then((next) => {
        if (signal.aborted) return;
        const topic = subs.find(sub => sub.name === name)?.topic;
        if (!next || !topic || !next.topics.includes(topic)) {
          renew(null);
          return;
        }
        resume(next.since, next.ledgerId);
        if (topic === CRAWL_RUN_TOPIC) invalidateRuns();
        if (topic === FAILURE_TOPIC) invalidateFailures();
      });
    },
  });

  const status = useMemo<LiveStatus>(
    () => (liveUrl && initial?.topics.length ? {
      state: live.state, lastEventAt: live.lastEventAt,
      logUrl: initial.topics.includes("log.tail") ? liveUrl : undefined,
    } : null),
    [liveUrl, initial, live.state, live.lastEventAt],
  );
  return <LiveSessionContext.Provider value={renew}>
    <OpsLiveStatusContext.Provider value={status}>{children}</OpsLiveStatusContext.Provider>
  </LiveSessionContext.Provider>;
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
