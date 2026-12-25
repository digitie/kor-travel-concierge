"use client";

import {
  DagsterCatalog, RunDetail, ScheduleBoard, projectOpsRunDetail, useOpsRunEvents, type OpsGet,
  type OpsDagsterCatalog, type OpsRunDetail, type OpsRunListItem, type OpsScheduleList,
} from "@kor-travel/ui/ops";
import { createPaginationBar } from "@kor-travel/ui/pagination-bar";
import { ErrorText } from "@kor-travel/ui/request-id-note";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Component, useState, type ReactNode } from "react";

import { useOpsAccess, useOpsActions } from "@/components/OpsAccess";
import { withErrorRequestId } from "@/lib/error-request-id";
import { DAGSTER_ACCESS_MESSAGE, DagsterAccessError, dagsterData, readDagster } from "@/lib/dagster";

const runHref = (id: string) => "/ops?view=dagster&run=" + encodeURIComponent(id);
const loadError = "Dagster 상태를 확인하지 못했습니다.";

function useDagster<T>(path: string, kind: keyof typeof dagsterData, enabled = true) {
  const { scopeKey } = useOpsAccess();
  return useQuery({
    queryKey: ["ops", "dagster", scopeKey, path],
    queryFn: ({ signal }) => readDagster<T>(path, dagsterData[kind], signal),
    enabled, retry: false, gcTime: 0, refetchInterval: 30_000,
    throwOnError: (error) => error instanceof DagsterAccessError,
  });
}

function Refresh({ error, stale, refresh }: { error: Error | null | undefined; stale: boolean; refresh: () => void }) {
  const message = loadError + (stale ? " 마지막 정상 조회를 표시합니다." : "");
  return <div className="space-y-2">
    {error && <p role="alert"><ErrorText>{withErrorRequestId(message, error)}</ErrorText></p>}
    <button type="button" className="min-h-11 underline" onClick={refresh}>{error ? "다시 시도" : "새로고침"}</button>
  </div>;
}

const getEvents: OpsGet = <T,>(path: string, params?: Parameters<OpsGet>[1], signal?: AbortSignal) => {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value != null) query.set(key, String(value));
  }
  return readDagster<T>(path.slice("/dagster/".length) + "?" + query, dagsterData.events,
    signal ?? AbortSignal.timeout(15000));
};

function DagsterRun({ id }: { id: string }) {
  const path = "runs/" + encodeURIComponent(id);
  const run = useDagster<OpsRunDetail>(path, "detail");
  const { scopeKey, capabilities } = useOpsAccess();
  const canReadLogs = capabilities.includes("logs");
  const detail = projectOpsRunDetail(run.data?.data, canReadLogs);
  const item = detail?.run;
  const { actions, restrict } = useOpsActions(() => void run.refetch());
  const { events, denied } = useOpsRunEvents({
    get: getEvents, runId: id, status: item?.status, scopeKey, allowed: canReadLogs && item?.run_id === id,
  });
  if (denied || (item && item.run_id !== id)) throw new DagsterAccessError(DAGSTER_ACCESS_MESSAGE);
  const domain = item?.tags["concierge/crawl_run_id"];
  return (
    <div className="space-y-3">
      <Link className="underline" href="/ops?view=dagster">실행 목록으로</Link>
      <Refresh error={run.error} stale={!!item} refresh={() => void run.refetch()} />
      {item && <section data-testid="concierge-selected-run" className="space-y-2 break-all">
        <p>{item.run_id} · {item.status} · 시간 상한: {item.max_runtime_ms ? item.max_runtime_ms / 1000 + "초" : "미확인"}</p>
        {canReadLogs && run.data?.native && <a className="underline" href={run.data.native} target="_blank" rel="noreferrer">Dagster 실행 로그</a>}
        {domain && /^[1-9]\d{0,9}$/.test(domain) && <p><Link className="underline" href={"/jobs/" + domain}>수집 작업 #{domain} 상세·중지·재시작</Link></p>}
      </section>}
      {(item || run.isLoading) && <RunDetail
        data={detail ? restrict(detail) : null} actions={run.isError ? undefined : actions}
        snapshotVersion={run.dataUpdatedAt} meta={run.data?.meta} loading={run.isLoading} links={{ run: runHref }}
        events={events}
      />}
    </div>
  );
}

// 인증 만료 또는 접근 불가 응답이면 전체 패널을 내려 마지막 정상 결과와 조회 캐시를 함께 폐기한다.
class AccessBoundary extends Component<{ children: ReactNode }> {
  state: { denied: string | null } = { denied: null };

  static getDerivedStateFromError(error: unknown) {
    if (!(error instanceof DagsterAccessError)) throw error;
    return { denied: error.message };
  }

  render() {
    return this.state.denied ? <div role="alert"><ErrorText>{this.state.denied}</ErrorText>
      <button type="button" className="ml-2 min-h-11 underline" onClick={() => this.setState({ denied: null })}>다시 시도</button>
      <Link className="ml-2 underline" href="/ops?view=dagster">실행 목록으로</Link>
    </div> : this.props.children;
  }
}

// 기존 목록은 이동할 수 있는 버튼만 같은 줄에 표시한다.
const { CursorPager } = createPaginationBar({
  Button: ({ "aria-label": label, disabled, loading, onClick }) => disabled ? null : (
    <button type="button" className="min-h-11" aria-disabled={loading || undefined} onClick={onClick}>
      {label}
    </button>
  ),
  cn: () => "contents [&>div]:contents",
  formatCount: value => String(value),
  nullGlyph: "—",
});

function DagsterList() {
  const [search, setSearch] = useState("");
  const [group, setGroup] = useState("active");
  const [cursor, setCursor] = useState<string | null>(null);
  const catalog = useDagster<OpsDagsterCatalog>("catalog", "catalog");
  const page = (key: string) => "runs?page_size=30&group=" + key +
    (group === key && cursor ? "&cursor=" + encodeURIComponent(cursor) : "");
  const active = useDagster<{ items: OpsRunListItem[] }>(page("active"), "runs");
  const finished = useDagster<{ items: OpsRunListItem[] }>(page("finished"), "runs");
  const queries = [catalog, active, finished];

  const labels = new Map(catalog.data?.data.locations.flatMap(location =>
    location.jobs.map(job => [job.job_key, job.label || job.name] as const)));
  const term = search.trim().toLowerCase();
  return (
    <section data-testid="concierge-common-dagster" className="min-w-0 space-y-5">
      <p>수집 결과·중지·재시작은 <Link className="underline" href="/jobs">작업 화면</Link>에서 확인합니다.</p>
      <Refresh error={queries.find(q => q.error)?.error} stale={queries.some(q => q.isError && !!q.data)}
        refresh={() => queries.forEach(q => void q.refetch())} />
      {catalog.data?.native && <a className="underline" href={catalog.data.native} target="_blank" rel="noreferrer">Dagster 코드 위치</a>}
      <DagsterCatalog data={catalog.data?.data ?? null} meta={catalog.data?.meta}
        loading={catalog.isLoading} links={{ run: runHref }} />
      <label className="block">실행 검색
        <input type="search" className="block min-h-11 w-full max-w-md rounded border border-kt-control-line p-2" placeholder="작업명, 상태, 실행 ID"
          value={search} onChange={event => setSearch(event.target.value)} />
      </label>
      {([["active", "진행 중·대기", active], ["finished", "최근 종료", finished]] as const).map(([key, title, query]) => {
        const matches = query.data?.data.items.filter(run =>
          [run.run_id, run.job_key, labels.get(run.job_key), run.status].join(" ").toLowerCase().includes(term));
        const next = query.data?.meta.page?.next_cursor;
        const isFirst = group !== key || !cursor;
        return <section key={key} aria-label={title} className="space-y-2">
          <h2 className="font-semibold">{title}</h2>
          {query.isLoading && <p role="status">실행 목록을 불러오는 중입니다.</p>}
          {matches?.length === 0 && <p>{term ? "검색 조건에 맞는 실행이 없습니다." : "실행이 없습니다."}</p>}
          <ul className="space-y-1 break-all">
            {matches?.map(run => <li key={run.run_id}>
              <Link className="underline" href={runHref(run.run_id)}>
                {labels.get(run.job_key) ?? run.job_key.split(":").at(-1)} · {run.status} · {run.run_id}
              </Link>
            </li>)}
          </ul>
          {(!isFirst || next) && (
            <CursorPager navAriaPrefix={title} isFirst={isFirst} hasNext={Boolean(next)}
              isFetching={query.isFetching} onFirst={() => setCursor(null)}
              onNext={() => { if (next) { setGroup(key); setCursor(next); } }} />
          )}
        </section>;
      })}
      <Link href="/ops?view=schedules" className="underline">스케줄·센서</Link>
    </section>
  );
}

function Schedules() {
  const schedules = useDagster<OpsScheduleList>("schedules", "schedules");
  const { actions, restrict } = useOpsActions(() => void schedules.refetch());
  return <>
    <Refresh error={schedules.error} stale={!!schedules.data} refresh={() => void schedules.refetch()} />
    <ScheduleBoard actions={schedules.isError ? undefined : actions} snapshotVersion={schedules.dataUpdatedAt}
      items={schedules.data?.data.items.map(restrict) ?? null} meta={schedules.data?.meta}
      loading={schedules.isLoading} links={{ run: runHref }} />
  </>;
}

export function OpsDagster({ runId, schedulesOnly }: { runId: string; schedulesOnly?: boolean }) {
  return <AccessBoundary key={schedulesOnly ? "schedules" : runId}>
    {schedulesOnly ? <Schedules /> : runId ? <DagsterRun id={runId} /> : <DagsterList />}
  </AccessBoundary>;
}
