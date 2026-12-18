import type { CrawlRunSummary, RunQueueSnapshot } from "./api";
import { crawlRunStatus } from "./crawl-run-status";

function targetLabel(run: CrawlRunSummary): string {
  return run.target_label ?? run.target_id ?? run.source ?? "작업";
}

// 작업 상태 라벨은 /jobs·/status와 같은 Common 운영 상태 레지스트리(crawl-run-status)를 쓴다.
export function buildRunQueueDisplay(
  snapshot: RunQueueSnapshot | undefined,
  isError: boolean,
) {
  const runs = snapshot?.items ?? [];
  const openAttentionCount = snapshot?.open_attention_count ?? 0;
  const runningCount = snapshot?.running_count ?? 0;
  const pendingCount = snapshot?.pending_count ?? 0;
  const activeCount = runningCount + pendingCount;
  const running = runs.filter((run) => run.state.toLowerCase() === "running");
  const pending = runs.filter((run) => run.state.toLowerCase() === "pending");
  const current = running[0] ?? pending[0] ?? null;
  const statusHref = openAttentionCount > 0 ? "/jobs?attention=open" : "/jobs";
  const summary = isError
    ? "작업 상태 오류"
    : current
      ? `${crawlRunStatus(current).label} · ${targetLabel(current)} · ${
          current.current_message ?? "로그 대기 중"
        }`
      : "유휴 상태";

  return {
    openAttentionCount,
    runningCount,
    pendingCount,
    activeCount,
    current,
    statusHref,
    summary,
  };
}
