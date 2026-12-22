import { describe, expect, it } from "vitest";

import type { CrawlRunSummary, RunQueueSnapshot } from "./api";
import { buildRunQueueDisplay } from "./run-queue-display";

function snapshot(items: Partial<CrawlRunSummary>[]): RunQueueSnapshot {
  return {
    items: items as CrawlRunSummary[],
    running_count: items.filter((run) => run.state === "running").length,
    pending_count: items.filter((run) => run.state === "pending").length,
    open_attention_count: 0,
  } as RunQueueSnapshot;
}

describe("헤더 작업 상태 요약", () => {
  it("작업 화면과 같은 Common 운영 상태 라벨을 쓴다", () => {
    const running = buildRunQueueDisplay(
      snapshot([{ job_id: "1", state: "running", target_label: "제주", current_message: "자막 확인" }]),
      false,
    );
    expect(running.summary).toBe("진행 중 · 제주 · 자막 확인");
    const pending = buildRunQueueDisplay(snapshot([{ job_id: "2", state: "pending", target_label: "부산" }]), false);
    expect(pending.summary).toBe("대기 중 · 부산 · 로그 대기 중");
  });

  it("작업이 없거나 조회에 실패하면 상태 문구만 둔다", () => {
    expect(buildRunQueueDisplay(snapshot([]), false).summary).toBe("유휴 상태");
    expect(buildRunQueueDisplay(undefined, true).summary).toBe("작업 상태 오류");
  });
});
