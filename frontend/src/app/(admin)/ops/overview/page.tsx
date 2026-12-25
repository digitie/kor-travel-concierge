"use client";

import {
  OPS_STATUS_TABLE, OpsDashboard, type OpsFailureSignature, type OpsRunListItem,
} from "@kor-travel/ui/ops";
import { ErrorText } from "@kor-travel/ui/request-id-note";
import { useQuery } from "@tanstack/react-query";

import { OpsAccess, useOpsAccess } from "@/components/OpsAccess";
import { DagsterAccessError, dagsterData, readDagster } from "@/lib/dagster";
import { withErrorRequestId } from "@/lib/error-request-id";
import { routes } from "@/lib/ops-menu";
import { readOps, session } from "@/lib/ops-read";

export default function OverviewPage() {
  return <OpsAccess required={["dagster", "failures"]}><Overview /></OpsAccess>;
}

function Overview() {
  const { scopeKey } = useOpsAccess();
  const runs = useQuery({
    queryKey: ["ops", "dagster", scopeKey, "runs?page_size=30&group=active"],
    queryFn: ({ signal }) => readDagster<{ items: OpsRunListItem[] }>(
      "runs?page_size=30&group=active", dagsterData.runs, signal,
    ).catch(error => {
      if (!signal.aborted && error instanceof DagsterAccessError) session.invalidate();
      throw error;
    }),
    retry: false, gcTime: 0, refetchInterval: 30_000,
  });
  const failures = useQuery({
    queryKey: ["ops", "failures", scopeKey, "overview"],
    queryFn: ({ signal }) => readOps<{ items: OpsFailureSignature[] }>("/failures?page_size=5", signal),
    retry: false, gcTime: 0, refetchInterval: 30_000,
  });
  if (runs.isLoading || failures.isLoading) return <p role="status">운영 개요를 불러오는 중입니다.</p>;
  const active = runs.isSuccess ? runs.data : undefined;
  const inbox = failures.isSuccess ? failures.data : undefined;
  const meta = active?.meta ?? inbox?.meta;
  if (!meta) return <p role="alert"><ErrorText>{withErrorRequestId("실행과 실패 알림을 조회하지 못했습니다. 30초마다 다시 확인합니다.", runs.error ?? failures.error)}</ErrorText></p>;
  const partial = Boolean(active?.meta.page?.next_cursor);
  const items = active?.data.items;
  // 자원 API의 대기열은 인스턴스 전체 값이다. 이 앱의 실행 목록만 센다.
  const count = (queued: boolean) => ({
    value: !items || partial ? null : items.filter(run =>
      ["QUEUED", "NOT_STARTED"].includes(run.status) === queued).length,
    note: partial ? "일부 실행만 조회됨" : "Concierge",
    href: routes.dagster,
  });
  const dagster = active?.meta.sources ?? [];
  const store = inbox?.meta.sources ?? [];
  const runSources = dagster.map(s => s.name);
  return <div className="min-w-0 space-y-3" data-testid="concierge-overview">
    {!active && <p role="alert"><ErrorText>{withErrorRequestId("실행 목록을 조회하지 못했습니다.", runs.error)}</ErrorText></p>}
    {!inbox && <p role="alert"><ErrorText>{withErrorRequestId("실패 알림을 조회하지 못했습니다.", failures.error)}</ErrorText></p>}
    <OpsDashboard
      meta={{ ...meta, sources: [...dagster, ...store] }}
      sources={{ running: runSources, queued: runSources, runs: runSources, failures: store.map(s => s.name) }}
      summary={{ running: count(false), queued: count(true) }}
      refreshLabel="30초마다 갱신"
      runLabel={partial ? "실행·대기 중 (일부)" : "실행·대기 중"}
      runs={items?.map(run => ({
        id: run.run_id, job: run.job_key.split(":").at(-1) || run.job_key,
        status: OPS_STATUS_TABLE.run[run.status], at: run.started_at, elapsedMs: run.duration_ms,
        href: routes.dagster + "&run=" + encodeURIComponent(run.run_id),
      })) ?? null}
      failureLabel="최근 실패 알림"
      failuresHref={routes.failures}
      failures={inbox?.data.items.map(row => ({
        id: row.signature, job: row.job_keys[0] || row.error_class || "실패",
        at: row.last_seen_at, reason: row.reason, repeats: "24시간 " + row.count_24h + "건",
        status: OPS_STATUS_TABLE.alert[row.state] ?? { label: row.state, tone: "neutral" },
        href: routes.failures + "&signature=" + encodeURIComponent(row.signature),
      })) ?? null}
    />
  </div>;
}
