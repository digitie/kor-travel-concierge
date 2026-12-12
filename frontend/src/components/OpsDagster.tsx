"use client";

import {
  DagsterCatalog, RunDetail, ScheduleBoard,
  type OpsDagsterCatalog, type OpsRunDetail, type OpsRunEvent, type OpsRunListItem, type OpsScheduleList,
} from "@kor-travel/ui/ops";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { readOps } from "@/lib/ops-read";

const runHref = (id: string) => "/ops?view=dagster&run=" + encodeURIComponent(id);

function DagsterRun({ id }: { id: string }) {
  const [cursor, setCursor] = useState<string | null>(null);
  const [errorsOnly, setErrorsOnly] = useState(false);
  const [stepKey, setStepKey] = useState<string | null>(null);
  const path = "/dagster/runs/" + encodeURIComponent(id);
  const params = new URLSearchParams({ errors_only: String(errorsOnly) });
  if (cursor) params.set("cursor", cursor);
  if (stepKey) params.set("step_key", stepKey);
  const run = useQuery({
    queryKey: ["ops", path], queryFn: ({ signal }) => readOps<OpsRunDetail>(path, signal), retry: false,
  });
  const events = useQuery({
    queryKey: ["ops", path, "events", errorsOnly, stepKey, cursor],
    queryFn: ({ signal }) => readOps<{ items: OpsRunEvent[] }>(path + "/events?" + params, signal),
    enabled: run.isSuccess,
    retry: false,
  });
  const domainRun = run.data?.data.run.tags["concierge/crawl_run_id"];
  return (
    <>
      {domainRun && <Link href={"/jobs/" + domainRun}>수집 작업 상세</Link>}
      <RunDetail
      data={run.data?.data ?? null} meta={run.data?.meta} loading={run.isLoading}
      error={run.error?.message} onRetry={() => void run.refetch()} links={{ run: runHref }}
      events={{
        items: events.data?.data.items ?? [],
        nextCursor: events.data?.meta.page?.next_cursor,
        hasPrev: cursor !== null,
        onFirst: () => setCursor(null),
        onNext: setCursor,
        errorsOnly,
        onErrorsOnlyChange: (next) => { setErrorsOnly(next); setCursor(null); },
        stepKey,
        onStepKeyChange: (next) => { setStepKey(next); setCursor(null); },
        loading: events.isLoading,
        error: events.error?.message,
        onRetry: () => void events.refetch(),
      }}
      />
    </>
  );
}

export function OpsDagster({ runId }: { runId: string }) {
  const [cursor, setCursor] = useState<string | null>(null);
  const catalog = useQuery({
    queryKey: ["ops", "dagster", "catalog"],
    queryFn: ({ signal }) => readOps<OpsDagsterCatalog>("/dagster/catalog", signal),
    enabled: !runId,
    retry: false,
  });
  const schedules = useQuery({
    queryKey: ["ops", "dagster", "schedules"],
    queryFn: ({ signal }) => readOps<OpsScheduleList>("/dagster/schedules", signal),
    enabled: !runId,
    retry: false,
  });
  const runs = useQuery({
    queryKey: ["ops", "dagster", "runs", cursor],
    queryFn: ({ signal }) => readOps<{ items: OpsRunListItem[] }>(
      "/dagster/runs?page_size=25" + (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""), signal,
    ),
    enabled: !runId,
    retry: false,
  });

  if (runId) return <DagsterRun key={runId} id={runId} />;

  const next = runs.data?.meta.page?.next_cursor;
  return (
    <div className="space-y-6">
      <DagsterCatalog data={catalog.data?.data ?? null} meta={catalog.data?.meta}
        loading={catalog.isLoading} error={catalog.error?.message} onRetry={() => void catalog.refetch()}
        links={{ run: runHref }} />
      <section className="space-y-2" aria-label="Dagster 실행 목록">
        <h2 className="font-semibold">실행 목록</h2>
        {runs.isLoading && <p role="status">실행 목록을 불러오는 중입니다.</p>}
        {runs.isError && <p role="alert">{runs.error.message}</p>}
        <ul className="space-y-1">
          {runs.data?.data.items.map((run) => (
            <li key={run.run_id}><Link className="underline" href={runHref(run.run_id)}>
              {run.job_key.split(":").at(-1)} · {run.status} · {run.run_id}
            </Link></li>
          ))}
        </ul>
        {cursor && <button type="button" onClick={() => setCursor(null)}>첫 페이지</button>}
        {next && <button type="button" onClick={() => setCursor(next)}>다음 페이지</button>}
      </section>
      <ScheduleBoard items={schedules.data?.data.items ?? null} meta={schedules.data?.meta}
        loading={schedules.isLoading} error={schedules.error?.message} onRetry={() => void schedules.refetch()}
        links={{ run: runHref }} />
    </div>
  );
}
