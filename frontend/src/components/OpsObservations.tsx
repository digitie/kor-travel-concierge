"use client";

import {
  CallExplorer, createOpsLogAdapter, OpsLogConsole, OpsJsonButton, OpsSessionBoundary,
  type OpsCallRecord, type OpsInboundRequestRecord, type OpsConsoleLogs, type OpsLogQuery,
  type OpsOutboundCallsData, type OpsPageRequest, type OpsConsoleTimeline,
} from "@kor-travel/ui/ops";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useCallback, useState } from "react";

import { OpsDagster } from "@/components/OpsDagster";
import { OpsFailures } from "@/components/OpsFailures";
import { readOps } from "@/lib/ops-read";

type View = "schedules" | "logs" | "calls" | "timeline" | "call" | "dagster" | "failures";
const requestHref = (id: string) => "/ops?view=timeline&request=" + encodeURIComponent(id);
const callHref = (id: string) => "/ops?view=call&call=" + encodeURIComponent(id);

async function readPage<T>(
  path: string, { pageSize, cursor }: OpsPageRequest, signal: AbortSignal,
  filters: Record<string, string | null | undefined> = {},
) {
  const params = new URLSearchParams({ page_size: String(pageSize) });
  if (cursor) params.set("cursor", cursor);
  for (const [key, value] of Object.entries(filters)) {
    if (value) params.set(key, value);
  }
  const { data, meta } = await readOps<{ items: T[] }>(path + "?" + params, signal);
  return { items: data.items, nextCursor: meta.page?.next_cursor, sources: meta.sources };
}

async function verifyAdmin(signal: AbortSignal) {
  await readOps("/capabilities", signal);
  return "concierge-admin";
}

function subscribeLogout(invalidate: () => void) {
  const channel = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel("concierge:logout");
  channel?.addEventListener("message", invalidate);
  window.addEventListener("concierge:ops-denied", invalidate);
  return () => {
    channel?.close();
    window.removeEventListener("concierge:ops-denied", invalidate);
  };
}

export function OpsObservations({ view, requestId, callId, runId, signature }: {
  view: View; requestId: string; callId: string; runId: string; signature: string;
}) {
  const content = (
    <div className="space-y-4">
      {view === "logs" && <Link className="underline" href="/ops?view=timeline">요청 타임라인</Link>}
      {view === "timeline" && <Link className="underline" href="/ops">로그로 돌아가기</Link>}
      {view === "schedules" && <OpsDagster runId="" schedulesOnly />}
      {view === "dagster" && <OpsDagster runId={runId} />}
      {view === "failures" && <OpsFailures signature={signature} />}
      {(view === "logs" || view === "timeline") && (
        <LogConsole key={view + requestId} requestId={requestId} />
      )}
      {view === "calls" && <CallExplorer requestHref={requestHref} callHref={callHref}
        fetchOutbound={async (signal) => {
          const { data, meta } = await readOps<OpsOutboundCallsData>("/calls/outbound", signal);
          return { data, sources: meta.sources };
        }}
        fetchCalls={(request, signal) => readPage<OpsCallRecord>("/calls/outbound/records", request, signal, request.filters)}
        fetchInbound={(request, signal) => readPage<OpsInboundRequestRecord>("/calls/inbound", request, signal)} />}
      {view === "call" && <CallDetail callId={callId} />}
    </div>
  );
  if (view !== "logs" && view !== "timeline" && view !== "calls" && view !== "call") return content;
  return (
    <OpsSessionBoundary scopeKey="concierge-admin" verify={verifyAdmin} subscribe={subscribeLogout}>
      {content}
    </OpsSessionBoundary>
  );
}

function loadLogs(query: OpsLogQuery, signal: AbortSignal) {
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries(query)) {
    if (value != null) params.set(name, String(value));
  }
  return readOps<OpsConsoleLogs>("/logs?" + params, signal);
}

const logs = createOpsLogAdapter({
  loadLogs,
  loadTimeline: (id, signal) => readOps<OpsConsoleTimeline>(
    "/timeline/" + encodeURIComponent(id) + "?local_only=true", signal,
  ),
}, { requireFirstCursor: true, include: ["actor", "detail"] });

function LogConsole({ requestId }: { requestId: string }) {
  const [detail, setDetail] = useState<OpsConsoleTimeline>();
  const loadTimeline = useCallback(async (id: string, signal: AbortSignal) => {
    const result = await logs.loadTimeline(id, signal);
    if (!signal.aborted && result.data.request_id === id) {
      const current = result.data;
      setDetail(current);
      signal.addEventListener("abort", () => {
        setDetail(previous => previous === current ? undefined : previous);
      }, { once: true });
    }
    return result;
  }, []);

  return (
    <>
      <OpsLogConsole initialRequestId={requestId || undefined} loadLogs={logs.loadLogs}
        loadTimeline={loadTimeline} requestNote="요청은 Concierge에 저장된 표본만 표시합니다."
        scopeNote="요청 흐름은 처음 200건까지 표시합니다."
        searchLimitNote="검색 후보가 1만 건을 넘었습니다. 기간이나 원천을 좁혀 주세요." />
      {detail && (
        <nav aria-label="선택한 요청 상세 링크" className="flex flex-wrap gap-3 break-all">
          <Link className="underline" href={requestHref(detail.request_id)}>요청 타임라인 바로가기</Link>
          {detail.items.filter(item => item.kind === "call" && item.app === "concierge").map(item => (
            <Link className="underline" key={item.ref} href={callHref(item.ref)}>호출 상세 {item.ref}</Link>
          ))}
        </nav>
      )}
    </>
  );
}

function CallDetail({ callId }: { callId: string }) {
  const call = useQuery({
    queryKey: ["ops", "call", callId],
    queryFn: ({ signal }) => readOps<OpsCallRecord>("/calls/" + encodeURIComponent(callId), signal),
    enabled: Boolean(callId),
    gcTime: 0,
    retry: false,
  });
  return (
    <>
      {call.isLoading && <p role="status">호출 기록을 불러오는 중입니다.</p>}
      {call.isError && <p role="alert">호출 기록을 불러오지 못했습니다.</p>}
      {call.data && (
        <dl className="space-y-2">
          <div><dt>대상</dt><dd>{call.data.data.target}</dd></div>
          <div><dt>메서드·응답</dt><dd>{call.data.data.method} {call.data.data.status ?? "응답 없음"}</dd></div>
          {call.data.data.request_id && (
            <div><dt>요청</dt><dd><Link href={requestHref(call.data.data.request_id)}>요청 타임라인</Link></dd></div>
          )}
          <div><dt>세부 기록</dt><dd><OpsJsonButton value={call.data.data} /></dd></div>
        </dl>
      )}
    </>
  );
}
