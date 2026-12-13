"use client";

import {
  CallExplorer, LogExplorer, OpsJsonButton, RequestExplorer, RequestTimeline,
  type OpsCallRecord, type OpsInboundRequestRecord, type OpsLogRecord,
  type OpsOutboundCallsData, type OpsPageRequest, type OpsTimelineData,
} from "@kor-travel/ui/ops";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { OpsDagster } from "@/components/OpsDagster";
import { OpsFailures } from "@/components/OpsFailures";
import { readOps } from "@/lib/ops-read";

type View = "logs" | "calls" | "timeline" | "call" | "dagster" | "failures";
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

export function OpsNav({ active }: { active: View | "resources" }) {
  return (
    <nav className="flex flex-wrap gap-4" aria-label="운영 콘솔">
      {[
        { view: "logs", href: "/ops", label: "로그" },
        { view: "calls", href: "/ops?view=calls", label: "API 호출" },
        { view: "timeline", href: "/ops?view=timeline", label: "요청 타임라인" },
        { view: "dagster", href: "/ops?view=dagster", label: "Dagster" },
        { view: "resources", href: "/ops/resources", label: "자원" },
        { view: "failures", href: "/ops?view=failures", label: "실패 알림" },
      ].map((item) => (
        <Link key={item.view} href={item.href} aria-current={active === item.view ? "page" : undefined}
          className="underline-offset-4 hover:underline aria-[current=page]:font-semibold">
          {item.label}
        </Link>
      ))}
      <Link href="/ops/x/jobs">수집 작업 큐</Link>
    </nav>
  );
}

export function OpsObservations({ view, requestId, callId, runId, signature }: {
  view: View; requestId: string; callId: string; runId: string; signature: string;
}) {
  const router = useRouter();
  const timeline = useQuery({
    queryKey: ["ops", "timeline", requestId],
    queryFn: ({ signal }) => readOps<OpsTimelineData>("/timeline/" + encodeURIComponent(requestId), signal),
    enabled: view === "timeline" && Boolean(requestId),
    retry: false,
  });
  const active = view === "call" ? "calls" : view;

  return (
    <div className="space-y-4">
      <OpsNav active={active} />
      {view === "dagster" && <OpsDagster runId={runId} />}
      {view === "failures" && <OpsFailures signature={signature} />}
      {view === "logs" && <LogExplorer requestHref={requestHref}
        fetchPage={(request, signal) => readPage<OpsLogRecord>("/logs", request, signal, request.filters)} />}
      {view === "calls" && <CallExplorer requestHref={requestHref} callHref={callHref}
        fetchOutbound={async (signal) => {
          const { data, meta } = await readOps<OpsOutboundCallsData>("/calls/outbound", signal);
          return { data, sources: meta.sources };
        }}
        fetchCalls={(request, signal) => readPage<OpsCallRecord>("/calls/outbound/records", request, signal, request.filters)}
        fetchInbound={(request, signal) => readPage<OpsInboundRequestRecord>("/calls/inbound", request, signal)} />}
      {view === "timeline" && (
        <>
          <RequestExplorer key={requestId} defaultValue={requestId} onOpen={(id) => router.push(requestHref(id))} />
          {requestId && <RequestTimeline data={timeline.data?.data} sources={timeline.data?.meta.sources}
            isLoading={timeline.isLoading} isError={timeline.isError} onRetry={() => void timeline.refetch()}
            refHref={(item) => item.kind === "call" && item.app === "concierge" ? callHref(item.ref) : null} />}
        </>
      )}
      {view === "call" && <CallDetail callId={callId} />}
    </div>
  );
}

function CallDetail({ callId }: { callId: string }) {
  const call = useQuery({
    queryKey: ["ops", "call", callId],
    queryFn: ({ signal }) => readOps<OpsCallRecord>("/calls/" + encodeURIComponent(callId), signal),
    enabled: Boolean(callId),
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
