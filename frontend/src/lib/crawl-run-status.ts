// 업무 큐 `crawl_runs`의 상태 값을 Common 운영 상태 레지스트리(`@kor-travel/ui/ops`)의 어휘로 옮기는 얇은 어댑터.
// 작업 화면(/jobs·/jobs/{id})의 배지·막대 tone은 모두 이 레지스트리를 거친다 — /ops Dagster 화면과 같은 라벨·tone이다.
// 레지스트리 밖 값은 Common 규칙대로 원문 라벨 + neutral로 그린다.
import {
  createOpsStatusRegistry,
  type OpsStatusEntry,
} from "@kor-travel/ui/ops";

import type { RunAttention } from "@/lib/api";
import { loginOutcomeLabel, runOutcome } from "@/lib/display-labels";

/** 작업 상태 입력. 단계 로그만 가진 화면도 쓰도록 state는 서버 원문 문자열을 받는다. */
export type CrawlRunStatusInput = {
  state: string;
  result: Record<string, unknown> | null;
};

/**
 * 앱 확장 표. Common `run`에 없는 쿼터 보류, `alert`의 concierge 의미(확인 필요·재시작됨),
 * 단계 로그의 `success` 수준만 더한다. 같은 라벨은 같은 tone이어야 한다(Common이 개발 모드에서 검사).
 */
export const crawlRunStatusRegistry = createOpsStatusRegistry({
  run: { QUOTA_DEFERRED: { label: "쿼터 보류", tone: "warning" } },
  alert: {
    open: { label: "확인 필요", tone: "destructive" },
    superseded: { label: "재시작됨", tone: "neutral" },
  },
  log_level: { SUCCESS: { label: "성공", tone: "success" } },
  // 저장소 health 검사가 실패로 답한 경우(장애). 응답이 없을 때의 "확인 불가"와 구분한다.
  // 설정으로 끈 저장소(RUSTFS_ENABLED=false)는 검사하지 않으므로 장애가 아니라 "꺼짐"이다(Common `delivery.disabled`와 같은 표기).
  source: {
    down: { label: "오류", tone: "destructive" },
    disabled: { label: "꺼짐", tone: "neutral" },
  },
  // 관리 로그인 기록 결과(`/status` 보안 기록) — Common 기본 domain에 없는 앱 고유 값(`app:` domain).
  "app:login_outcome": {
    succeeded: { label: "성공", tone: "success" },
    failed: { label: "실패", tone: "destructive" },
    denied: { label: "거부", tone: "warning" },
  },
});

const RUN_STATE_KEYS: Readonly<Record<string, string>> = {
  pending: "QUEUED",
  running: "STARTED",
  stale: "STALLED",
  done: "SUCCESS",
  failed: "FAILURE",
  cancelled: "CANCELED",
  canceled: "CANCELED",
};

const ATTENTION_KEYS: Readonly<Record<RunAttention, string>> = {
  open: "open",
  acknowledged: "acked",
  superseded: "superseded",
  resolved: "resolved",
};

/** 작업 상태(+완료 결과의 쿼터 보류) → Common `run` 값. */
export function crawlRunStatusKey(run: CrawlRunStatusInput): string {
  // 쿼터 보류 판정은 `runOutcome` 하나가 정본이다(완료 결과의 명시적 boolean true만).
  if (runOutcome(run) === "quota_deferred") return "QUOTA_DEFERRED";
  const state = (run.state ?? "").trim().toLowerCase();
  return RUN_STATE_KEYS[state] ?? run.state;
}

export function crawlRunStatus(run: CrawlRunStatusInput): OpsStatusEntry {
  return crawlRunStatusRegistry.get("run", crawlRunStatusKey(run));
}

export function crawlRunAttention(attention: RunAttention): OpsStatusEntry {
  return crawlRunStatusRegistry.get(
    "alert",
    ATTENTION_KEYS[attention] ?? attention,
  );
}

/** 단계 로그 수준(`info`·`success`·`warning`·`error`) → Common `log_level`. */
export function crawlLogLevel(level: string): OpsStatusEntry {
  return crawlRunStatusRegistry.get("log_level", level.trim().toUpperCase());
}

/** RustFS 상태 응답(`/storage/rustfs`·지표 `storage`) 중 판정에 쓰는 부분. */
export type StorageHealthInput = {
  enabled?: boolean | null;
  health?: { ok: boolean } | null;
};

/**
 * RustFS 상태 → `source` 값. 설정으로 끈 저장소는 꺼짐, 검사 실패(ok=false)는 장애,
 * 응답 자체가 없으면 확인 불가다. 백엔드는 꺼진 저장소에도 `health.ok=false`를 주므로 `enabled`를 먼저 본다.
 */
export function storageHealthStatus(storage: StorageHealthInput | null | undefined): OpsStatusEntry {
  const key =
    storage?.enabled === false
      ? "disabled"
      : !storage?.health
        ? "unavailable"
        : storage.health.ok
          ? "ok"
          : "down";
  return crawlRunStatusRegistry.get("source", key);
}

/** 로그인 결과(`/status` 보안 기록) → 앱 domain `app:login_outcome`. 표 밖 값은 원문 라벨 + neutral이다. */
export function loginOutcomeStatus(
  outcome: string | null | undefined,
): OpsStatusEntry {
  const key = (outcome ?? "").trim().toLowerCase();
  if (!key) return { label: loginOutcomeLabel(outcome), tone: "neutral" };
  return crawlRunStatusRegistry.get("app:login_outcome", key);
}
