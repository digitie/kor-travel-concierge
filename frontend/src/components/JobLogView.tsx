"use client";

import { formatKst, OpsStaticLog, OpsToneBadge, prepareOpsStaticLog, redactText } from "@kor-travel/ui/ops";

import type { RunStatusLog } from "@/lib/api";
import { crawlLogLevel, crawlRunStatus } from "@/lib/crawl-run-status";
import { CopyButton } from "@/components/CopyButton";

// 작업(`crawl_runs`)의 상태·현재 메시지·오류·단계 로그를 보여준다.
// 작업 상세(/jobs/{id})와 작업 상세 본문(JobDetailView)이 쓴다. 배지·시각은 Common 운영 화면과 같은 표기다.
// 단계 로그는 Common `OpsStaticLog`(읽기 전용 줄 목록·가림·전체 복사)로 그리고, 작업 정보까지 묶은 보고서는
// 따로 복사한다.

export type JobLogLike = {
  job_id?: string | null;
  state: string;
  // 완료 결과의 쿼터 보류를 요약·배지와 같게 판정하려고 받는다.
  result?: Record<string, unknown> | null;
  current_message: string | null;
  last_error: string | null;
  status_logs: RunStatusLog[];
};

// 로그 줄은 시각만(KST HH:mm:ss) 보인다. 해석할 수 없는 값은 원문 그대로 둔다. 전체 시각은 보고서 복사 본문에 있다.
function logTime(value: string): string {
  return formatKst(value)?.slice(11) ?? value;
}

function statusLogLines(logs: readonly RunStatusLog[]): string[] {
  return logs.map((log) => `${logTime(log.timestamp)} [${crawlLogLevel(log.level).label}] ${log.message}`);
}

function buildJobReport(status: JobLogLike): string {
  // 복사에서도 화면과 같은 최근 행만 남긴다. 보고서의 전체 시각·원래 수준은 유지한다.
  const log = prepareOpsStaticLog(status.status_logs.map(
    entry => `${entry.timestamp} [${entry.level}] ${entry.message}`,
  ));
  const lines = [
    "[작업 정보]",
    "job_id: " + redactText(status.job_id ?? "-"),
    "상태: " + redactText(crawlRunStatus({ state: status.state, result: status.result ?? null }).label),
    "현재 메시지: " + redactText(status.current_message ?? "-"),
    "오류: " + redactText(status.last_error ?? "-"),
    "",
    "[상태 로그] (" + status.status_logs.length + ")" + (log.omitted ? " 앞 " + log.omitted + "줄 생략" : ""),
    ...log.shown,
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
        <CopyButton text={buildJobReport(status)} label="작업 보고 복사" />
      </div>

      {status.current_message ? (
        <div className="flex flex-col gap-1">
          <p className="text-xs text-muted-foreground">현재 메시지</p>
          <p className="break-words whitespace-pre-wrap">
            {redactText(status.current_message)}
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
            {redactText(status.last_error)}
          </pre>
        </div>
      ) : null}

      <OpsStaticLog
        label="상태 로그"
        lines={statusLogLines(status.status_logs)}
        heightClassName="max-h-72"
        testId="job-status-log"
      />
    </div>
  );
}
