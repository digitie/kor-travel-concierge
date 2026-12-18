import { findToneConflict } from "@kor-travel/ui/ops";
import { describe, expect, it } from "vitest";

import {
  crawlLogLevel,
  crawlRunAttention,
  crawlRunStatus,
  crawlRunStatusKey,
  crawlRunStatusRegistry,
  loginOutcomeStatus,
  storageHealthStatus,
} from "@/lib/crawl-run-status";

describe("crawl run → Common 운영 상태 레지스트리", () => {
  it("작업 상태를 Common run 값으로 옮긴다", () => {
    expect(crawlRunStatusKey({ state: "pending", result: null })).toBe("QUEUED");
    expect(crawlRunStatusKey({ state: "running", result: null })).toBe("STARTED");
    expect(crawlRunStatusKey({ state: "stale", result: null })).toBe("STALLED");
    expect(crawlRunStatusKey({ state: "done", result: {} })).toBe("SUCCESS");
    expect(crawlRunStatusKey({ state: "failed", result: null })).toBe("FAILURE");
    expect(crawlRunStatusKey({ state: "cancelled", result: null })).toBe("CANCELED");
  });

  it("명시적 boolean true만 쿼터 보류로 본다", () => {
    expect(crawlRunStatusKey({ state: "done", result: { quota_deferred: "true" } })).toBe("SUCCESS");
    expect(crawlRunStatusKey({ state: "running", result: { quota_deferred: true } })).toBe("STARTED");
  });

  it("모르는 상태는 원문 라벨·neutral, canceled 별칭은 취소됨이다", () => {
    expect(crawlRunStatus({ state: "mystery", result: null })).toEqual({ label: "mystery", tone: "neutral" });
    expect(crawlRunStatus({ state: "canceled", result: null })).toEqual(
      crawlRunStatus({ state: "cancelled", result: null }),
    );
    expect(crawlLogLevel("trace")).toEqual({ label: "TRACE", tone: "neutral" });
  });

  it("쿼터로 보류된 완료는 앱 확장 값(warning)이다", () => {
    expect(
      crawlRunStatus({ state: "done", result: { quota_deferred: true } }),
    ).toEqual({ label: "쿼터 보류", tone: "warning" });
  });

  it("라벨과 tone은 Common 표를 따른다", () => {
    expect(crawlRunStatus({ state: "done", result: {} })).toEqual({ label: "성공", tone: "success" });
    expect(crawlRunStatus({ state: "failed", result: null })).toEqual({ label: "실패", tone: "destructive" });
    expect(crawlRunStatus({ state: "running", result: null }).tone).toBe("info");
  });

  it("확인 상태는 alert 값으로 그린다", () => {
    expect(crawlRunAttention("open")).toEqual({ label: "확인 필요", tone: "destructive" });
    expect(crawlRunAttention("acknowledged").tone).toBe("warning");
    expect(crawlRunAttention("superseded")).toEqual({ label: "재시작됨", tone: "neutral" });
    expect(crawlRunAttention("resolved").tone).toBe("success");
  });

  it("단계 로그 수준은 log_level 값이다", () => {
    expect(crawlLogLevel("error").tone).toBe("destructive");
    expect(crawlLogLevel("warning").tone).toBe("warning");
    expect(crawlLogLevel("success")).toEqual({ label: "성공", tone: "success" });
    expect(crawlLogLevel("info").tone).toBe("info");
  });

  it("앱 확장 표도 같은 라벨⇒같은 tone 불변을 지킨다", () => {
    expect(findToneConflict(crawlRunStatusRegistry.table)).toBeNull();
  });

  it("저장소 health 실패는 장애(destructive), 응답 없음은 확인 불가다", () => {
    expect(storageHealthStatus({ enabled: true, health: { ok: true } }).tone).toBe("success");
    expect(storageHealthStatus({ enabled: true, health: { ok: false } })).toEqual({ label: "오류", tone: "destructive" });
    expect(storageHealthStatus({ health: { ok: false } })).toEqual({ label: "오류", tone: "destructive" });
    expect(storageHealthStatus(undefined)).toEqual({ label: "확인 불가", tone: "warning" });
    expect(storageHealthStatus({ enabled: true })).toEqual({ label: "확인 불가", tone: "warning" });
  });

  it("설정으로 끈 RustFS는 오류·확인 불가가 아니라 꺼짐이다", () => {
    // 백엔드는 RUSTFS_ENABLED=false여도 health.ok=false를 돌려준다.
    expect(storageHealthStatus({ enabled: false, health: { ok: false } })).toEqual({ label: "꺼짐", tone: "neutral" });
    expect(storageHealthStatus({ enabled: false })).toEqual({ label: "꺼짐", tone: "neutral" });
  });

  it("로그인 결과 tone", () => {
    expect(loginOutcomeStatus("succeeded")).toEqual({ label: "성공", tone: "success" });
    expect(loginOutcomeStatus("denied")).toEqual({ label: "거부", tone: "warning" });
    expect(loginOutcomeStatus("weird").tone).toBe("neutral");
  });
});
