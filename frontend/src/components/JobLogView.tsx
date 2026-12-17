"use client";

import { formatKst, OpsToneBadge } from "@kor-travel/ui/ops";

import { keyedItems } from "@/lib/keyed-items";
import type { RunStatusLog } from "@/lib/api";
import { crawlLogLevel, crawlRunStatus } from "@/lib/crawl-run-status";
import { CopyButton } from "@/components/CopyButton";

// 작업(`crawl_runs`)의 상태·현재 메시지·오류·단계 로그를 보여주고 전체를 복사한다.
// 작업 상세(/jobs/{id})와 작업 상세 본문(JobDetailView)이 쓴다. 배지·시각은 Common 운영 화면과 같은 표기다.

export type JobLogLike = {
  job_id?: string | null;
  state: string;
  // 완료 결과의 쿼터 보류를 요약·배지와 같게 판정하려고 받는다.
  result?: Record<string, unknown> | null;
  current_message: string | null;
  last_error: string | null;
  status_logs: RunStatusLog[];
};

// 로그 줄은 시각만(KST HH:mm:ss) 보인다. 해석할 수 없는 값은 원문 그대로 둔다. 전체 시각은 복사 본문에 있다.
function logTime(value: string): string {
  return formatKst(value)?.slice(11) ?? value;
}

function buildJobReport(status: JobLogLike): string {
  const lines = [
    "[작업 정보]",
    `job_id: ${status.job_id ?? "-"}`,
    `상태: ${crawlRunStatus({ state: status.state, result: status.result ?? null }).label}`,
    `현재 메시지: ${status.current_message ?? "-"}`,
    `오류: ${status.last_error ?? "-"}`,
    "",
    `[상태 로그] (${status.status_logs.length})`,
    ...status.status_logs.map(
      (log) => `${log.timestamp} [${log.level}] ${log.message}`,
    ),
  ];
  return lines.join("\n");
}

export function JobLogView({ status }: { status: JobLogLike }) {
  return (
    <div className="flex flex-col gap-3 text-sm">
      <div className="flex items-center justify-between gap-2">
        <OpsToneBadge
          entry={crawlRunStatus({
            state: status.state,
            result: status.result ?? null,
          })}
        />
        <CopyButton text={buildJobReport(status)} label="전체 복사" />
      </div>

      {status.current_message ? (
        <div className="flex flex-col gap-1">
          <p className="text-xs text-muted-foreground">현재 메시지</p>
          <p className="break-words whitespace-pre-wrap">
            {status.current_message}
          </p>
        </div>
      ) : null}

      {status.last_error ? (
        <div className="flex flex-col gap-1 rounded-control border border-destructive bg-destructive-tint p-2">
          <p className="text-xs font-semibold text-destructive">오류 상세</p>
          <pre
            aria-label="오류 상세"
            role="region"
            tabIndex={0}
            className="max-h-48 overflow-auto break-words whitespace-pre-wrap text-xs text-destructive"
          >
            {status.last_error}
          </pre>
        </div>
      ) : null}

      <div className="flex flex-col gap-1">
        <p className="text-xs text-muted-foreground">
          상태 로그 ({status.status_logs.length})
        </p>
        <div
          aria-label="상태 로그"
          className="flex max-h-72 flex-col gap-1.5 overflow-y-auto rounded-panel border border-border p-2"
          role="region"
          tabIndex={0}
        >
          {status.status_logs.length === 0 ? (
            <p className="text-xs text-muted-foreground">로그가 없습니다.</p>
          ) : (
            keyedItems(status.status_logs, (log) => JSON.stringify([log.timestamp, log.level, log.message])).map(({ item: log, key }) => (
              <div key={key} className="flex flex-col gap-0.5 text-xs">
                <span className="flex items-center gap-1.5 text-muted-foreground">
                  <OpsToneBadge entry={crawlLogLevel(log.level)} />
                  <time dateTime={log.timestamp}>{logTime(log.timestamp)}</time>
                </span>
                <span className="break-words whitespace-pre-wrap">
                  {log.message}
                </span>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
