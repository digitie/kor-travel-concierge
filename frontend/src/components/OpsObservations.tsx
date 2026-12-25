"use client";

import {
  CallExplorer, createOpsReaders, OpsLogWorkspace, OpsJsonButton,
  OpsRequestTimelineScreen, publicOpsCall, type OpsCallRecord, type OpsTimelineItem,
} from "@kor-travel/ui/ops";
import { ErrorText } from "@kor-travel/ui/request-id-note";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useLogConnection } from "@/components/OpsLive";

import { OpsAccess, useOpsAccess } from "@/components/OpsAccess";
import { OpsDagster } from "@/components/OpsDagster";
import { OpsFailures } from "@/components/OpsFailures";
import { withErrorRequestId } from "@/lib/error-request-id";
import { getOps, readOps, session } from "@/lib/ops-read";

type View = "schedules" | "logs" | "calls" | "timeline" | "call" | "dagster" | "failures";
const required: Record<View, string[]> = {
  schedules: ["dagster"], dagster: ["dagster"], logs: ["logs"], timeline: ["logs"],
  calls: ["calls"], call: ["calls", "logs"], failures: ["failures"],
};
const requestHref = (id: string) => "/ops?view=timeline&request=" + encodeURIComponent(id);
const callHref = (id: string) => "/ops?view=call&call=" + encodeURIComponent(id);

const { logs, calls } = createOpsReaders(getOps, session.invalidate, { outboundRecords: true, localTimeline: true });
const links = {
  refHref: (item: OpsTimelineItem) => item.app !== "concierge" ? null :
    item.kind === "request" ? requestHref(item.ref) : item.kind === "call" ? callHref(item.ref) : null,
};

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
      {view === "timeline" && requestId ? <>
        <p>요청 흐름은 처음 200건까지 표시합니다.</p>
        <OpsRequestTimelineScreen requestId={requestId} loadTimeline={logs.loadTimeline} links={links} />
      </> : (view === "logs" || view === "timeline") && <LogConsole />}
      {view === "calls" && <Calls />}
      {view === "call" && <CallDetail callId={callId} />}
    </div>
  );
  return <OpsAccess required={required[view]}>{content}</OpsAccess>;
}

const include = ["actor", "detail"] as const;

function LogConsole() {
  return <OpsLogWorkspace {...logs} include={include} links={links} live={useLogConnection()}
    requestNote="요청은 Concierge에 저장된 표본만 표시합니다."
    scopeNote="요청 흐름은 처음 200건까지 표시합니다."
    searchLimitNote="검색 후보가 1만 건을 넘었습니다. 기간이나 원천을 좁혀 주세요." />;
}

function Calls() {
  const { capabilities } = useOpsAccess();
  if (!capabilities.includes("logs")) return <CallExplorer fetchOutbound={calls.fetchOutbound} />;
  return <CallExplorer requestHref={requestHref} callHref={callHref} {...calls} />;
}

function CallDetail({ callId }: { callId: string }) {
  const { scopeKey } = useOpsAccess();
  const call = useQuery({
    queryKey: ["ops", "call", scopeKey, callId],
    queryFn: async ({ signal }) => {
      const result = await readOps<OpsCallRecord>("/calls/" + encodeURIComponent(callId), signal);
      if (result.data.call_id !== callId) throw new Error("호출 식별자를 확인하세요.");
      return publicOpsCall(result.data);
    },
    enabled: Boolean(callId),
    gcTime: 0,
    retry: false,
  });
  return (
    <>
      {call.isLoading && <p role="status">호출 기록을 불러오는 중입니다.</p>}
      {call.isError && <p role="alert"><ErrorText>{withErrorRequestId("호출 기록을 불러오지 못했습니다.", call.error)}</ErrorText></p>}
      {call.data && (
        <dl className="space-y-2">
          <div><dt>대상</dt><dd>{call.data.target}</dd></div>
          <div><dt>메서드·응답</dt><dd>{call.data.method} {call.data.status ?? "응답 없음"}</dd></div>
          {call.data.request_id && (
            <div><dt>요청</dt><dd><Link href={requestHref(call.data.request_id)}>요청 타임라인</Link></dd></div>
          )}
          <div><dt>세부 기록</dt><dd><OpsJsonButton value={call.data} /></dd></div>
        </dl>
      )}
    </>
  );
}
