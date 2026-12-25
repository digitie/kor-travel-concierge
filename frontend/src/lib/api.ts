import { readAdminIdentityResponse } from "@kor-travel/ui/admin-identity";
import type {
  ExternalKey,
  ExternalKeyChanges,
  ExternalKeyIssue,
  ExternalKeyIssued,
  ExternalKeyUsage,
} from "@kor-travel/ui/public-api-keys";
import type { ProviderKeyItem } from "@kor-travel/ui/settings";
import type { AiSearchConfig } from "@kor-travel/ui/ai-search";
import {
  parseAiSearchSettings,
  type AiSearchSettingsResponse,
} from "@kor-travel/ui/ai-search-settings";

// 브라우저는 항상 same-origin Next BFF(`/api/v1/*` Route Handler)로 요청한다.
// Route Handler가 서버 사이드에서 백엔드로 프록시하며 인증 코드(`X-API-Key`)를
// 주입하므로 브라우저 번들에는 API 키를 노출하지 않는다(ADR-24).
// 기본값은 빈 문자열(상대 경로)이다.
export const API_BASE_URL = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "").replace(
  /\/$/,
  "",
);

// 브라우저 지도용 VWorld 키는 build 입력이 아니다 — UI 서버가 실행 시 env에서 읽어 내려준다
// (lib/vworld-browser-key.ts, components/VWorldKeyProvider.tsx, T-212).

export type HarvestTargetType =
  | "auto"
  | "keyword"
  | "channel"
  | "playlist"
  | "video";
export type HarvestContentFilter = "both" | "shorts" | "videos";
export type DestinationSort = "latest" | "mention_count" | "name" | "category";
export type DestinationExportFormat = "xlsx" | "gpx" | "kml";

export type ListEnvelope<T> = {
  items: T[];
  next_cursor: string | null;
  has_more: boolean;
  total: number;
  newest_id: number | null;
  newer_than: number;
};

export type ListPagination = {
  limit?: number;
  cursor?: string | null;
  newerThanId?: number | null;
};

export type StartHarvestInput = {
  targetType: HarvestTargetType;
  targetValue: string;
  maxVideos: number;
  // true면 영상 수집만 하고 자막 생성은 건너뛴다(자막 전 확인 게이팅).
  skipTranscript?: boolean;
  // 설정하면 해당 분 간격으로 반복 수집(source_target 등록).
  repeatIntervalMinutes?: number | null;
  // 반복 횟수(0이면 무한). repeatIntervalMinutes가 있을 때만 의미.
  repeatMaxRuns?: number | null;
  // 콘텐츠 유형 필터: both(숏츠+동영상)/shorts(숏츠만)/videos(동영상만).
  contentFilter?: HarvestContentFilter;
  // true면 강제 다운로드(증분 워터마크 무시, 처음부터 재수집).
  force?: boolean;
  // 카테고리 매칭 실패 시 쓸 기본 카테고리 코드(unknown=0).
  defaultCategoryCode?: string | null;
};

export type SourceTargetSummary = {
  id: number;
  target_type: HarvestTargetType | string;
  source_value: string;
  display_name: string | null;
  target_type_label?: string | null;
  target_label?: string | null;
  is_active: boolean;
  scan_interval_minutes: number | null;
  max_runs: number;
  max_videos: number | null;
  default_category_code: string | null;
  default_category_label: string | null;
  run_count: number;
  next_crawl_at: string | null;
  last_crawled_at: string | null;
  last_scan_at: string | null;
  last_seen_video_published_at: string | null;
  scan_failure_count: number;
  last_scan_error: string | null;
  created_at: string | null;
};

export type RunState =
  | "pending"
  | "running"
  | "done"
  | "failed"
  | "cancelled";

export type ActiveRunState = Extract<RunState, "pending" | "running">;

export type HarvestJob = {
  job_id: string;
  state: RunState;
};

export type HarvestStatus = {
  job_id: string;
  state: RunState;
  progress: number;
  current_message: string | null;
  status_logs: RunStatusLog[];
  last_error: string | null;
  result: Record<string, unknown> | null;
};

export type RunStatusLog = {
  timestamp: string;
  level: "info" | "success" | "warning" | "error" | string;
  message: string;
  progress: number | null;
};

export type RunAttention =
  | "open"
  | "acknowledged"
  | "superseded"
  | "resolved";

export type RunOutcome =
  | "active"
  | "succeeded"
  | "quota_deferred"
  | "failed"
  | "cancelled";

export type DestinationSummary = {
  place_id: number;
  name: string;
  description?: string | null;
  gemini_enriched_description?: string | null;
  latitude: number;
  longitude: number;
  category: string | null;
  category_code_suggestion?: string | null;
  sigungu_code?: string | null;
  sigungu_name?: string | null;
  legal_dong_code?: string | null;
  legal_dong_name?: string | null;
  official_address: string | null;
  road_address?: string | null;
  is_geocoded: boolean;
  mention_count: number;
  source_channel_count: number;
  source_videos: PlaceSourceVideo[];
};

export type PlaceSourceVideo = {
  mapping_id: number;
  video_id: string;
  video_title: string;
  video_url: string;
  channel_id: string;
  channel_name: string | null;
  timestamp_start: string | null;
  timestamp_end: string | null;
  ai_summary: string;
  speaker_note: string | null;
};

export type ReviewQueueReason =
  | "ungrounded"
  | "name_mismatch"
  | "region_mismatch"
  | "source_conflict"
  | "source_low_confidence"
  | "source_uncertain"
  | "ambiguous"
  | "no_result"
  | "vworld_unrefined_single"
  | "foreign"
  | "description_only"
  | "visual_only"
  | "provider_missing"
  | "extraction_only";

export type ReviewSourceKind =
  | "transcript"
  | "url_summary"
  | "reconcile"
  | "manual"
  | "geocoding"
  | "description"
  | "visual";

export type ReviewCandidateSort = "newest" | "oldest";
export type ReviewCandidateStatus = "needs_review" | "ignored" | "removed";
export type CandidateReviewState =
  | "needs_review"
  | "ignored"
  | "deleted"
  | "matched"
  | "user_corrected";
export type CandidateUndoDescriptor = {
  candidate_id: number;
  token: string;
};
export type ReviewGroundingStatus =
  | "verified_raw"
  | "unverified"
  | "missing"
  | "not_applicable"
  | "legacy_unknown";

export type UnmatchedCandidate = {
  id: number;
  video_id: string;
  video_title: string;
  channel_title: string | null;
  ai_place_name: string;
  location_hint: string | null;
  candidate_category: string | null;
  candidate_category_code: string | null;
  match_status: string;
  review_state: CandidateReviewState;
  state_revision: number;
  last_client_operation_id: string | null;
  video_is_excluded: boolean;
  undo?: CandidateUndoDescriptor | null;
  confidence_score: number | null;
  source_kind: ReviewSourceKind;
  grounding_status: ReviewGroundingStatus;
  created_at: string;
  queue_reason: ReviewQueueReason;
  timestamp_start: string | null;
  // POI 추출 LLM의 국내 여부 판정. null=미판정, true=국내, false=해외.
  is_domestic: boolean | null;
};

export type CrawlRunSummary = {
  job_id: string;
  job_type: string;
  source: string;
  target_type: string | null;
  target_id: string | null;
  // 사람이 읽을 수 있는 라벨(백엔드가 채움). 없으면 프런트에서 원시값으로 폴백.
  target_type_label?: string | null;
  target_label?: string | null;
  job_type_label?: string | null;
  state: RunState;
  progress: number;
  current_message: string | null;
  // 입력 payload의 최대 영상 수(진행 중에도 노출). result가 아니라 payload 출처.
  max_videos?: number | null;
  default_category_code?: string | null;
  default_category_label?: string | null;
  // 반복 대상으로 등록된 harvest면 그 source_target id, 1회성이면 null.
  source_target_id?: number | null;
  status_logs: RunStatusLog[];
  retry_count: number;
  last_error: string | null;
  restart_of_run_id: string | null;
  attention: RunAttention | null;
  result: Record<string, unknown> | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
};

export type RunQueueSnapshot = {
  items: CrawlRunSummary[];
  open_attention_count: number;
  running_count: number;
  pending_count: number;
  has_more: boolean;
  user_job_types: string[];
};

export const RUN_QUEUE_QUERY_KEY = ["run-queue"] as const;
export const AI_SEARCH_KEY = ["ai-search-settings"] as const;
export const RUN_QUEUE_STALE_TIME_MS = 10_000;
export const RUN_QUEUE_REFETCH_INTERVAL_MS = 10_000;
export const RUN_HISTORY_REFETCH_INTERVAL_MS = 60_000;
export const RUN_QUEUE_OBSERVER_OPTIONS = {
  staleTime: RUN_QUEUE_STALE_TIME_MS,
  refetchOnMount: false,
  retryOnMount: false,
} as const;

export function runQueueRefetchDelay(
  lastUpdatedAt: number,
  now = Date.now(),
): number {
  if (lastUpdatedAt <= 0) return RUN_QUEUE_REFETCH_INTERVAL_MS;
  return Math.max(
    1,
    RUN_QUEUE_REFETCH_INTERVAL_MS - Math.max(0, now - lastUpdatedAt),
  );
}

export function runQueueRefetchInterval(
  state: {
    fetchStatus: "fetching" | "paused" | "idle";
    dataUpdatedAt: number;
    errorUpdatedAt: number;
  },
  now = Date.now(),
): number | false {
  if (state.fetchStatus !== "idle") return false;
  return runQueueRefetchDelay(
    Math.max(state.dataUpdatedAt, state.errorUpdatedAt),
    now,
  );
}

export type AuditLogSummary = {
  id: number;
  actor_type: string;
  action: string;
  target_type: string;
  target_id: string | null;
  payload: Record<string, unknown> | null;
  created_at: string;
};

export type RustfsAssetSummary = {
  asset_type: string;
  count: number;
  size_bytes: number;
};

export type RustfsStatus = {
  enabled: boolean;
  endpoint: string;
  console_url: string;
  retention_policy: string;
  health: {
    ok: boolean;
    url: string;
    status_code: number | null;
    error: string | null;
  };
  assets: RustfsAssetSummary[];
};

export type RuntimeSettings = {
  // gemini_engine_version은 선택된 AI 엔진(Gemini 또는 DeepSeek)을 가리킨다.
  gemini_engine_version: string;
  gemini_engine_default: string;
  // Gemini + DeepSeek 통합 엔진 선택지.
  gemini_engine_options: string[];
  // 모든 AI 프롬프트 앞에 붙는 사전 프롬프트(미설정 시 기본 예제).
  ai_preprompt: string;
  ai_preprompt_default: string;
};

export type RuntimeSettingsUpdate = {
  gemini_engine_version?: string;
  ai_preprompt?: string;
};

/** 외부 API 키의 상태(Common `provider_keys.api`). 값은 오지 않는다. */
export type ProviderKeySettings = {
  /** 암호화 키가 있어 새 값을 저장할 수 있는가. 지우기는 거짓이어도 된다. */
  writable: boolean;
  provider_keys: ProviderKeyItem[];
};

export type LoginEventSummary = {
  id: number;
  event_type: "login" | "logout" | string;
  outcome: "succeeded" | "failed" | "denied" | string;
  attempted_username: string | null;
  reason: string | null;
  client_ip: string | null;
  user_agent: string | null;
  next_path: string | null;
  created_at: string;
};

export type ResolveCandidateInput = {
  action: "match_existing" | "create_place" | "ignore";
  expectedRevision: number;
  clientOperationId: string;
  placeId?: number;
  correctedName?: string;
  lat?: number;
  lon?: number;
  officialAddress?: string;
  roadAddress?: string;
  category?: string;
  // 드롭다운으로 강제하는 8자리 카탈로그 코드(있으면 category를 label로 덮어씀).
  categoryCode?: string;
  apiSource?: PlaceSearchProvider | "manual";
  selectedHit?: SelectedPlaceHitEvidence;
  duplicateResolution?: "merge_existing" | "create_new";
  duplicatePlaceId?: number;
  reviewNote?: string;
};

export type CandidateMutationPayload = {
  id: number;
  video_id: string;
  ai_place_name: string;
  match_status: string;
  review_state: CandidateReviewState;
  state_revision: number;
  last_client_operation_id: string | null;
  video_is_excluded: boolean;
  undo?: CandidateUndoDescriptor | null;
  matched_place_id: number | null;
  feature_export_status: string;
};

export type CandidateMutationPlace = {
  place_id: number;
  name: string;
  description: string | null;
  gemini_enriched_description: string | null;
  official_address: string | null;
  road_address: string | null;
  latitude: number;
  longitude: number;
  category: string | null;
  category_code_suggestion: string | null;
  sigungu_code: string | null;
  sigungu_name: string | null;
  legal_dong_code: string | null;
  legal_dong_name: string | null;
  api_source: string | null;
  is_geocoded: boolean;
};

export type ResolveCandidateResult = {
  status: string;
  client_operation_id: string;
  candidate: CandidateMutationPayload;
  place: CandidateMutationPlace | null;
  mapping_id: number | null;
  undo: CandidateUndoDescriptor;
};

export type DeleteCandidateResult = {
  deleted: true;
  id: number;
  client_operation_id: string;
  state_revision: number;
  review_state: "deleted";
  undo: CandidateUndoDescriptor;
};

export type ReopenCandidateResult = {
  status: string;
  reopened_from: CandidateReviewState;
  candidate: CandidateMutationPayload;
};

export type CategoryOption = {
  code: string;
  label: string;
  depth: number | null;
  tier1_name: string | null;
};

function harvestPayload(input: StartHarvestInput) {
  return {
    query: input.targetType === "keyword" ? input.targetValue : undefined,
    channel_id: input.targetType === "channel" ? input.targetValue : undefined,
    playlist_id: input.targetType === "playlist" ? input.targetValue : undefined,
    video_id: input.targetType === "video" ? input.targetValue : undefined,
    // 자동: 링크/검색어를 그대로 보내면 백엔드가 종류를 판별한다.
    auto_input: input.targetType === "auto" ? input.targetValue : undefined,
    max_videos: input.maxVideos,
    skip_transcript: input.skipTranscript ?? false,
    repeat_interval_minutes: input.repeatIntervalMinutes ?? undefined,
    repeat_max_runs: input.repeatMaxRuns ?? undefined,
    content_filter: input.contentFilter ?? "both",
    // 강제 다운로드: 증분 워터마크를 무시하고 처음부터 다시 수집.
    force: input.force ?? false,
    default_category_code: input.defaultCategoryCode ?? undefined,
  };
}

// 백엔드 요청 공통 헤더. 인증 코드(`X-API-Key`)는 브라우저가 아니라 same-origin BFF
// Route Handler가 서버 사이드에서 주입한다(ADR-24). 브라우저는 키를 보유하지 않는다.
function buildHeaders(extra: HeadersInit = {}): HeadersInit {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  return { ...headers, ...(extra as Record<string, string>) };
}

export class ApiRequestError extends Error {
  readonly status: number;
  readonly body: unknown;
  /** 서버가 발급한 요청 번호(`X-Request-ID`). 운영 기록에서 이 요청을 찾을 때 쓴다. */
  readonly requestId: string | null;

  constructor(
    status: number,
    body: unknown,
    message: string,
    requestId: string | null = null,
  ) {
    super(message);
    this.name = "ApiRequestError";
    this.status = status;
    this.body = body;
    this.requestId = requestId;
  }
}

function responseRequestId(response: Response): string | null {
  return response.headers.get("x-request-id")?.trim() || null;
}

/** 오류의 요청 번호. 화면이 다시 감싼 오류는 `cause`를 따라가 찾고, 응답이 없던 오류는 null이다. */
export function apiErrorRequestId(error: unknown): string | null {
  const seen = new Set<unknown>();
  let current = error;
  while (current instanceof Error && !seen.has(current)) {
    if (current instanceof ApiRequestError) return current.requestId;
    seen.add(current);
    current = current.cause;
  }
  return null;
}

export function formatApiErrorDetail(body: unknown, rawBody: string): string {
  if (typeof body === "string" && body.trim()) {
    return body.trim();
  }
  if (body && typeof body === "object") {
    const record = body as Record<string, unknown>;
    for (const key of ["detail", "message", "error"]) {
      const value = record[key];
      if (typeof value === "string" && value.trim()) {
        return value.trim();
      }
      if (value && typeof value === "object") {
        const nested = value as Record<string, unknown>;
        for (const nestedKey of ["detail", "message", "error"]) {
          const nestedValue = nested[nestedKey];
          if (typeof nestedValue === "string" && nestedValue.trim()) {
            return nestedValue.trim();
          }
        }
      }
    }
    try {
      const serialized = JSON.stringify(body);
      if (serialized) return serialized;
    } catch {
      // JSON 직렬화가 불가능한 오류 객체는 아래 원문으로 표시한다.
    }
  }
  return rawBody.trim();
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await requestOk(path, init);
  return (await response.json()) as T;
}

async function requestOk(path: string, init: RequestInit = {}): Promise<Response> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: buildHeaders(init.headers),
  });
  if (!response.ok) {
    if (
      response.status === 401 &&
      typeof window !== "undefined" &&
      window.location.pathname !== "/login"
    ) {
      const next = `${window.location.pathname}${window.location.search}`;
      window.location.assign(`/login?next=${encodeURIComponent(next)}`);
    }
    const rawBody = await response.text();
    let body: unknown = rawBody;
    try {
      body = JSON.parse(rawBody);
    } catch {
      // JSON이 아닌 upstream/BFF 오류는 원문을 보존한다.
    }
    const detail = formatApiErrorDetail(body, rawBody);
    const message = detail.length > 240 ? `${detail.slice(0, 240)}...` : detail;
    throw new ApiRequestError(
      response.status,
      body,
      message
        ? `API 요청 실패(${response.status}): ${message}`
        : `API 요청 실패(${response.status})`,
      responseRequestId(response),
    );
  }
  return response;
}

// 외부 공급 API 테스트용 raw 프로브. requestJson과 달리 실패해도 throw/redirect 하지
// 않고 상태·본문·지연을 그대로 돌려준다(관리자 API 테스트 페이지에서 사용). 호출은
// same-origin BFF를 거치므로 서버 전용 백엔드 키가 주입된다.
export type ApiProbeResult = {
  status: number;
  ok: boolean;
  ms: number;
  body: unknown;
  rawText: string;
  requestId: string | null;
};

export async function probeApi(path: string): Promise<ApiProbeResult> {
  const started =
    typeof performance !== "undefined" ? performance.now() : Date.now();
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: buildHeaders(),
  });
  const status = response.status;
  const ok = response.ok;
  const rawText = response.status === 204 ? "" : await response.text();
  const ended =
    typeof performance !== "undefined" ? performance.now() : Date.now();
  let body: unknown = rawText;
  try {
    body = JSON.parse(rawText);
  } catch {
    // 비 JSON 응답은 원문 문자열 그대로 둔다.
  }
  return {
    status,
    ok,
    ms: Math.round(ended - started),
    body,
    rawText,
    requestId: responseRequestId(response),
  };
}

export type ThemeItem = { value: string; title: string; poi_count: number };
export type ThemeSummaryItem = ThemeItem & {
  kind: "channel" | "playlist" | "keyword";
  first_mapping_id: number;
  latest_mapping_id: number;
};
export type ThemeList = {
  channels: ThemeItem[];
  playlists: ThemeItem[];
  keywords: ThemeItem[];
};

export function groupThemeItems(items: ThemeSummaryItem[]): ThemeList {
  const grouped: ThemeList = { channels: [], playlists: [], keywords: [] };
  for (const item of items) {
    const legacyItem: ThemeItem = {
      value: item.value,
      title: item.title,
      poi_count: item.poi_count,
    };
    if (item.kind === "channel") grouped.channels.push(legacyItem);
    else if (item.kind === "playlist") grouped.playlists.push(legacyItem);
    else grouped.keywords.push(legacyItem);
  }
  return grouped;
}

export async function listThemesPage(
  pagination: ListPagination = {},
): Promise<ListEnvelope<ThemeSummaryItem>> {
  const params = new URLSearchParams({
    limit: String(pagination.limit ?? 100),
  });
  if (pagination.cursor) params.set("cursor", pagination.cursor);
  if (pagination.newerThanId != null) {
    params.set("newer_than_id", String(pagination.newerThanId));
  }
  return requestJson<ListEnvelope<ThemeSummaryItem>>(
    `/api/v1/themes?${params.toString()}`,
  );
}

export async function listThemes(): Promise<ThemeList> {
  const items: ThemeSummaryItem[] = [];
  let cursor: string | null = null;
  do {
    const page = await listThemesPage({ limit: 500, cursor });
    items.push(...page.items);
    cursor = page.has_more ? page.next_cursor : null;
  } while (cursor);
  return groupThemeItems(items);
}

export async function startHarvest(input: StartHarvestInput): Promise<HarvestJob> {
  return requestJson<HarvestJob>("/api/v1/harvest", {
    method: "POST",
    body: JSON.stringify(harvestPayload(input)),
  });
}

export async function triggerPoiBatch(): Promise<{
  enqueued_jobs: number;
  videos: number;
  job_ids: string[];
}> {
  return requestJson("/api/v1/jobs/poi-batch", { method: "POST" });
}

export async function getHarvestStatus(jobId: string): Promise<HarvestStatus> {
  return requestJson<HarvestStatus>(`/api/v1/harvest/${jobId}`);
}

export async function startTranscript(jobId: string): Promise<HarvestJob> {
  return requestJson<HarvestJob>(`/api/v1/harvest/${jobId}/transcript`, {
    method: "POST",
  });
}

export type DestinationGroupDim = "none" | "channel" | "playlist" | "keyword";

export type DestinationFilter = {
  channelId?: string | null;
  playlistId?: string | null;
  keyword?: string | null;
  videoId?: string | null;
  category?: string | null;
  query?: string | null;
  district?: string | null;
};

export type ReviewCandidateFilter = Pick<
  DestinationFilter,
  "channelId" | "playlistId" | "keyword"
> & {
  query?: string | null;
  sort?: ReviewCandidateSort;
  isDomestic?: boolean | null;
  status?: ReviewCandidateStatus;
  queueReason?: ReviewQueueReason | null;
  sourceKind?: ReviewSourceKind | null;
  grounding?: ReviewGroundingStatus | null;
};

export const REVIEW_BULK_SELECTION_MAX = 500;
export const REVIEW_BULK_FILTER_MAX = 10_000;
export const REVIEW_BULK_CHUNK_SIZE = 100;
export const REVIEW_BULK_CANDIDATE_ID_MAX = 2_147_483_647;

export type ReviewBulkAction = "ignore" | "delete" | "reopen";
export type ReviewBulkFilterStatus = "needs_review" | "removed";

/**
 * 검수 목록 cursor와 무관한 서버 bulk membership 조건이다. `is_domestic=null`과
 * 명시적 false를 구분하고, sort/limit/cursor/newer_than/candidate deep-link는
 * 애초에 타입과 직렬화 대상에 포함하지 않는다.
 */
export type ReviewBulkFilterSnapshot<
  Status extends ReviewBulkFilterStatus = ReviewBulkFilterStatus,
> = {
  channel_id?: string;
  playlist_id?: string;
  keyword?: string;
  q?: string;
  is_domestic: boolean | null;
  status: Status;
  reason?: ReviewQueueReason;
  source_kind?: ReviewSourceKind;
  grounding?: ReviewGroundingStatus;
};

export type ReviewBulkSelectionScope = {
  kind: "selection";
  candidateIds: number[];
};

export type ReviewBulkFilterScope<
  Status extends ReviewBulkFilterStatus = ReviewBulkFilterStatus,
> = {
  kind: "filter";
  filter: ReviewBulkFilterSnapshot<Status>;
};

export type ReviewBulkScope =
  | ReviewBulkSelectionScope
  | ReviewBulkFilterScope<"needs_review">
  | ReviewBulkFilterScope<"removed">;

export type ReviewBulkScopeForAction<Action extends ReviewBulkAction> =
  Action extends "reopen"
    ? ReviewBulkSelectionScope | ReviewBulkFilterScope<"removed">
    : ReviewBulkSelectionScope | ReviewBulkFilterScope<"needs_review">;

export type ReviewBulkPreviewInputForAction<
  Action extends ReviewBulkAction,
> = Action extends ReviewBulkAction
  ? { action: Action; scope: ReviewBulkScopeForAction<Action> }
  : never;

export type ReviewBulkPreviewInput =
  ReviewBulkPreviewInputForAction<ReviewBulkAction>;

export type ReviewBulkPreview = {
  operation_id: string;
  confirmation_token: string;
  expires_at: string;
  total: number;
  chunk_size: number;
};

export type ReviewBulkExecuteInput = {
  operationId: string;
  confirmationToken: string;
  cursor: string | null;
  requestId: string;
};

export type ReviewBulkItemIssue = {
  candidate_id: number;
  code: string;
  message: string;
};

/** processed/succeeded/issues는 해당 request_id chunk의 증분 receipt다. */
export type ReviewBulkExecuteResult = {
  operation_id: string;
  request_id: string;
  processed: number;
  succeeded: number;
  conflicts: ReviewBulkItemIssue[];
  failed: ReviewBulkItemIssue[];
  remaining: number;
  next_cursor: string | null;
  complete: boolean;
};

export type DestinationFacets = {
  channels: { id: string; title: string; place_count: number }[];
  playlists: { id: string; title: string; place_count: number }[];
  keywords: { value: string; place_count: number }[];
  categories: { value: string; place_count: number }[];
  districts: { value: string; label: string; place_count: number }[];
};

export async function listDestinationsPage(
  sort: DestinationSort = "latest",
  filter?: DestinationFilter,
  pagination: ListPagination = {},
): Promise<ListEnvelope<DestinationSummary>> {
  const params = new URLSearchParams({ sort });
  if (pagination.limit != null) params.set("limit", String(pagination.limit));
  if (pagination.cursor) params.set("cursor", pagination.cursor);
  if (pagination.newerThanId != null) {
    params.set("newer_than_id", String(pagination.newerThanId));
  }
  if (filter?.channelId) params.set("channel_id", filter.channelId);
  if (filter?.playlistId) params.set("playlist_id", filter.playlistId);
  if (filter?.keyword) params.set("keyword", filter.keyword);
  if (filter?.videoId) params.set("video_id", filter.videoId);
  if (filter?.category) params.set("category", filter.category);
  if (filter?.query) params.set("q", filter.query);
  if (filter?.district) params.set("district", filter.district);
  return requestJson<ListEnvelope<DestinationSummary>>(
    `/api/v1/destinations?${params.toString()}`,
  );
}

// 결과 보기 그룹화용 출처 facet(유튜버/재생목록/검색어별 장소 수).
export async function listDestinationFacets(): Promise<DestinationFacets> {
  return requestJson<DestinationFacets>("/api/v1/destinations/facets");
}

/** 검수 큐 그룹화용 **후보 provenance** facet(T-187): 확정 장소가 없는 출처도 노출. */
export type ReviewSourceFacetItem = {
  value: string;
  label: string;
  candidate_count: number;
};

export type ReviewSourceFacets = {
  channels: ReviewSourceFacetItem[];
  playlists: ReviewSourceFacetItem[];
  keywords: ReviewSourceFacetItem[];
};

/**
 * 검수 큐 provenance facet을 조회한다. 그룹 차원(channel/playlist/keyword 선택)은
 * 보내지 않아 count가 그룹 전환과 무관하게 현재 목록 filter만 반영한다(T-187).
 */
export async function listReviewSourceFacets(
  filter?: ReviewCandidateFilter,
): Promise<ReviewSourceFacets> {
  const params = new URLSearchParams();
  if (filter?.query) params.set("q", filter.query);
  if (filter?.isDomestic != null) {
    params.set("is_domestic", String(filter.isDomestic));
  }
  if (filter?.status) params.set("status", filter.status);
  if (filter?.queueReason) params.set("reason", filter.queueReason);
  if (filter?.sourceKind) params.set("source_kind", filter.sourceKind);
  if (filter?.grounding) params.set("grounding", filter.grounding);
  const qs = params.toString();
  return requestJson<ReviewSourceFacets>(
    `/api/v1/destinations/review-facets${qs ? `?${qs}` : ""}`,
  );
}

export function buildDestinationExportUrl({
  format,
  placeIds,
  sort = "mention_count",
}: {
  format: DestinationExportFormat;
  placeIds: number[];
  sort?: DestinationSort;
}) {
  const params = new URLSearchParams({ format, sort });
  if (placeIds.length > 0) {
    params.set("ids", placeIds.join(","));
  }
  return `${API_BASE_URL}/api/v1/destinations/export?${params.toString()}`;
}

export async function listUnmatchedCandidates(
  filter?: ReviewCandidateFilter,
  limit = 2000,
): Promise<UnmatchedCandidate[]> {
  return (await listUnmatchedCandidatesPage(filter, { limit })).items;
}

/**
 * 홈 배너(T-192)용 검수 대기 건수. 기본 필터(needs_review)의 envelope `total`만
 * 쓰고, 무거운 후보 payload는 limit=1로 최소화한다(목록 계약 재사용, 재구현 아님).
 */
export async function getReviewPendingCount(): Promise<number> {
  const page = await listUnmatchedCandidatesPage(undefined, { limit: 1 });
  return page.total;
}

export async function listUnmatchedCandidatesPage(
  filter?: ReviewCandidateFilter,
  pagination: ListPagination = {},
): Promise<ListEnvelope<UnmatchedCandidate>> {
  const params = new URLSearchParams();
  params.set("limit", String(pagination.limit ?? 2000));
  if (pagination.cursor) params.set("cursor", pagination.cursor);
  if (pagination.newerThanId != null) {
    params.set("newer_than_id", String(pagination.newerThanId));
  }
  if (filter?.channelId) params.set("channel_id", filter.channelId);
  if (filter?.playlistId) params.set("playlist_id", filter.playlistId);
  if (filter?.keyword) params.set("keyword", filter.keyword);
  if (filter?.query) params.set("q", filter.query);
  if (filter?.sort) params.set("sort", filter.sort);
  if (filter?.isDomestic != null) {
    params.set("is_domestic", String(filter.isDomestic));
  }
  if (filter?.status) params.set("status", filter.status);
  if (filter?.queueReason) params.set("reason", filter.queueReason);
  if (filter?.sourceKind) params.set("source_kind", filter.sourceKind);
  if (filter?.grounding) params.set("grounding", filter.grounding);
  const qs = params.toString();
  return requestJson<ListEnvelope<UnmatchedCandidate>>(
    `/api/v1/destinations/unmatched${qs ? `?${qs}` : ""}`,
  );
}

function normalizedReviewBulkCandidateIds(candidateIds: number[]): number[] {
  const normalized: number[] = [];
  const seen = new Set<number>();
  for (const candidateId of candidateIds) {
    if (
      !Number.isSafeInteger(candidateId) ||
      candidateId <= 0 ||
      candidateId > REVIEW_BULK_CANDIDATE_ID_MAX
    ) {
      throw new Error("일괄 검수 후보 ID는 양의 정수여야 합니다.");
    }
    if (seen.has(candidateId)) continue;
    seen.add(candidateId);
    normalized.push(candidateId);
  }
  if (normalized.length === 0) {
    throw new Error("일괄 검수할 후보를 한 개 이상 선택해야 합니다.");
  }
  if (normalized.length > REVIEW_BULK_SELECTION_MAX) {
    throw new Error(
      `일괄 검수 후보는 최대 ${REVIEW_BULK_SELECTION_MAX}개까지 선택할 수 있습니다.`,
    );
  }
  return normalized;
}

function nonEmptyReviewBulkFilterValue(
  value: string | null | undefined,
): string | undefined {
  const normalized = value?.trim();
  return normalized || undefined;
}

/**
 * 호출자가 잘못 넘긴 cursor/sort/limit/deep-link 속성이 JSON spread로 새어 나가지
 * 않도록 서버가 허용한 membership 필드만 명시적으로 열거한다.
 */
function reviewBulkFilterPayload(filter: ReviewBulkFilterSnapshot) {
  return {
    channel_id: nonEmptyReviewBulkFilterValue(filter.channel_id),
    playlist_id: nonEmptyReviewBulkFilterValue(filter.playlist_id),
    keyword: nonEmptyReviewBulkFilterValue(filter.keyword),
    q: nonEmptyReviewBulkFilterValue(filter.q),
    // null(전체)과 false(해외)를 truthy 검사로 합치지 않는다.
    is_domestic:
      typeof filter.is_domestic === "boolean" ? filter.is_domestic : null,
    status: filter.status ?? "needs_review",
    reason: filter.reason,
    source_kind: filter.source_kind,
    grounding: filter.grounding,
  };
}

export async function previewReviewBulk(
  input: ReviewBulkPreviewInput,
  signal?: AbortSignal,
): Promise<ReviewBulkPreview> {
  const scope =
    input.scope.kind === "selection"
      ? {
          kind: "selection" as const,
          candidate_ids: normalizedReviewBulkCandidateIds(
            input.scope.candidateIds,
          ),
        }
      : {
          kind: "filter" as const,
          filter: reviewBulkFilterPayload(input.scope.filter),
        };
  return requestJson<ReviewBulkPreview>(
    "/api/v1/destinations/unmatched/bulk/preview",
    {
      method: "POST",
      body: JSON.stringify({ action: input.action, scope }),
      signal,
    },
  );
}

/** 같은 operation/request/cursor 입력은 response-loss 재시도에서도 동일한 body다. */
export async function executeReviewBulk(
  input: ReviewBulkExecuteInput,
  signal?: AbortSignal,
): Promise<ReviewBulkExecuteResult> {
  return requestJson<ReviewBulkExecuteResult>(
    "/api/v1/destinations/unmatched/bulk/execute",
    {
      method: "POST",
      body: JSON.stringify({
        operation_id: input.operationId,
        confirmation_token: input.confirmationToken,
        cursor: input.cursor,
        request_id: input.requestId,
      }),
      signal,
    },
  );
}

export type ReprocessStage = "transcript" | "correction" | "poi";

// 검수에서 선택한 영상들을 지정 단계부터 다시 처리(자막/교정/POI). 장바구니 재처리.
export async function reprocessVideos(
  videoIds: string[],
  startStage: ReprocessStage,
): Promise<{
  enqueued_jobs: number;
  videos: number;
  job_ids: string[];
  start_stage: ReprocessStage;
}> {
  return requestJson("/api/v1/destinations/reprocess", {
    method: "POST",
    body: JSON.stringify({ video_ids: videoIds, start_stage: startStage }),
  });
}

// 검수에서 관련 없거나 질 낮은 동영상을 제외(삭제) — 관련 POI 삭제 + 이후 수집 스킵.
export async function excludeVideo(
  videoId: string,
  reason?: string,
): Promise<{
  video_id: string;
  deleted_candidates: number;
  deleted_mappings: number;
  deleted_places: number;
}> {
  return requestJson(
    `/api/v1/destinations/videos/${encodeURIComponent(videoId)}/exclude`,
    {
      method: "POST",
      body: JSON.stringify({ reason: reason ?? null }),
    },
  );
}

export async function listRuns({
  state,
  terminal,
  attention,
  userJobsOnly,
  limit = 12,
  jobTypes,
}: {
  state?: "pending" | "running" | "done" | "failed" | string;
  terminal?: boolean;
  attention?: RunAttention;
  userJobsOnly?: boolean;
  limit?: number;
  jobTypes?: readonly string[];
} = {}): Promise<CrawlRunSummary[]> {
  return (
    await listRunsPage({
      state,
      terminal,
      attention,
      userJobsOnly,
      limit,
      jobTypes,
    })
  ).items;
}

export async function listRunsPage({
  state,
  terminal,
  attention,
  userJobsOnly,
  limit = 12,
  jobTypes,
  cursor,
  newerThanId,
}: {
  state?: "pending" | "running" | "done" | "failed" | string;
  terminal?: boolean;
  attention?: RunAttention;
  userJobsOnly?: boolean;
  limit?: number;
  jobTypes?: readonly string[];
  cursor?: string | null;
  newerThanId?: number | null;
} = {}): Promise<ListEnvelope<CrawlRunSummary>> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (state) {
    params.set("state", state);
  }
  if (terminal) params.set("terminal", "true");
  if (attention) params.set("attention", attention);
  if (userJobsOnly) params.set("user_jobs_only", "true");
  if (jobTypes && jobTypes.length > 0) {
    params.set("job_types", jobTypes.join(","));
  }
  if (cursor) params.set("cursor", cursor);
  if (newerThanId != null) {
    params.set("newer_than_id", String(newerThanId));
  }
  return requestJson<ListEnvelope<CrawlRunSummary>>(
    `/api/v1/runs?${params.toString()}`,
  );
}

export async function listRunQueue(): Promise<RunQueueSnapshot> {
  return requestJson<RunQueueSnapshot>("/api/v1/runs/queue");
}

// "수집" 화면 "최근 1회성 수집" 패널 전용 — 반복 대상 실행과 페이지 예산을
// 공유하는 일반 `listRunsPage({jobTypes:["harvest"]})`와 달리, 서버가 최근 harvest를
// 넓게 훑어 반복 등록 없는 것만 대상별 최신 1건씩 이미 걸러 돌려준다.
export async function listOneTimeHarvestRuns({
  limit = 20,
}: { limit?: number } = {}): Promise<CrawlRunSummary[]> {
  const params = new URLSearchParams({ limit: String(limit) });
  const { items } = await requestJson<{ items: CrawlRunSummary[] }>(
    `/api/v1/runs/one-time-harvest?${params.toString()}`,
  );
  return items;
}

export async function runSourceTargetNow(
  id: number,
  force = false,
): Promise<HarvestJob> {
  const qs = force ? "?force=true" : "";
  return requestJson<HarvestJob>(`/api/v1/source-targets/${id}/run-now${qs}`, {
    method: "POST",
  });
}

export async function listAuditLogs(): Promise<AuditLogSummary[]> {
  return requestJson<AuditLogSummary[]>("/api/v1/audit-logs?limit=10");
}

export async function getRustfsStatus(): Promise<RustfsStatus> {
  return requestJson<RustfsStatus>("/api/v1/storage/rustfs");
}

async function requestAiSearchSettings(
  init?: RequestInit,
): Promise<AiSearchSettingsResponse> {
  const data = parseAiSearchSettings(
    await requestJson<unknown>("/api/v1/settings/ai-search", init),
  );
  if (!data) throw new MalformedResponseError("심층 조사 설정");
  return data;
}

export function getAiSearchSettings() {
  return requestAiSearchSettings();
}

export function updateAiSearchSettings({ model }: AiSearchConfig) {
  return requestAiSearchSettings({
    method: "PUT",
    body: JSON.stringify({ model }),
  });
}

export async function getRuntimeSettings(): Promise<RuntimeSettings> {
  return requestJson<RuntimeSettings>("/api/v1/settings");
}

export async function updateRuntimeSettings(
  input: RuntimeSettingsUpdate,
): Promise<{ status: string; settings: RuntimeSettings }> {
  return requestJson<{ status: string; settings: RuntimeSettings }>("/api/v1/settings", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function getProviderKeys(): Promise<ProviderKeySettings> {
  return requestJson<ProviderKeySettings>("/api/v1/settings/provider-keys");
}

/** 빠진 이름은 그대로 두고 `null`은 저장한 값을 지운다. */
export function updateProviderKeys(values: Record<string, string | null>): Promise<ProviderKeySettings> {
  return requestJson<ProviderKeySettings>("/api/v1/settings/provider-keys", {
    method: "PATCH",
    body: JSON.stringify({ provider_keys: values }),
  });
}

const PUBLIC_API_KEYS = "/api/v1/admin/public-api-keys";

export function listPublicApiKeys(): Promise<ExternalKey[]> {
  return requestJson<ExternalKey[]>(PUBLIC_API_KEYS);
}

/** 원문은 이 응답에 한 번만 나온다. 캐시나 로그에 남기지 않는다. */
export function createPublicApiKey(input: ExternalKeyIssue): Promise<ExternalKeyIssued> {
  return requestJson<ExternalKeyIssued>(PUBLIC_API_KEYS, { method: "POST", body: JSON.stringify(input) });
}

/** 보낸 항목만 바뀐다. */
export function updatePublicApiKey(id: string, changes: ExternalKeyChanges): Promise<ExternalKey> {
  return requestJson<ExternalKey>(`${PUBLIC_API_KEYS}/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: JSON.stringify(changes),
  });
}

export function revokePublicApiKey(id: string): Promise<ExternalKey> {
  return requestJson<ExternalKey>(`${PUBLIC_API_KEYS}/${encodeURIComponent(id)}`, { method: "DELETE" });
}

/** 한국 날짜로 30일 치. */
export function getPublicApiKeyUsage(id: string, signal: AbortSignal): Promise<ExternalKeyUsage[]> {
  return requestJson<ExternalKeyUsage[]>(`${PUBLIC_API_KEYS}/${encodeURIComponent(id)}/usage`, { signal });
}

export async function listLoginEvents(): Promise<LoginEventSummary[]> {
  return requestJson<LoginEventSummary[]>("/api/v1/admin/login-events?limit=20");
}

/**
 * 현재 actor와 실효 기준 역할(낮은 순, `{actor, roles}`). 본문은 해석하지 않고 그대로 돌려준다 — 역할은 Common
 * `useAdminRoles`/`hasAdminRole`로만 읽는다(AC-17, `@/lib/admin-identity`).
 */
export async function getAdminIdentity(): Promise<unknown> {
  // HTTP 오류는 기존 처리를 유지하고, 2xx 형식 오류는 이전 권한을 대체한다.
  const result = await readAdminIdentityResponse(await requestOk("/api/v1/admin/me"));
  if (result.kind !== "identity") throw new Error("관리자 응답을 읽지 못했습니다.");
  return result.body;
}

export async function resolveCandidate(
  candidateId: number,
  input: ResolveCandidateInput,
): Promise<ResolveCandidateResult> {
  return requestJson<ResolveCandidateResult>(
    `/api/v1/destinations/unmatched/${candidateId}/resolve`,
    {
      method: "POST",
      body: JSON.stringify({
        action: input.action,
        expected_revision: input.expectedRevision,
        client_operation_id: input.clientOperationId,
        place_id: input.placeId,
        corrected_name: input.correctedName,
        lat: input.lat,
        lon: input.lon,
        official_address: input.officialAddress,
        road_address: input.roadAddress,
        category: input.category,
        category_code: input.categoryCode,
        api_source: input.apiSource,
        selected_hit: input.selectedHit,
        duplicate_resolution: input.duplicateResolution,
        duplicate_place_id: input.duplicatePlaceId,
        review_note: input.reviewNote,
      }),
    },
  );
}

// 검수/보정 카테고리 강제용 8자리 카탈로그(정적이라 캐시 적극 활용).
export async function listCategories(): Promise<CategoryOption[]> {
  return requestJson<CategoryOption[]>("/api/v1/categories");
}

// 외부 검색결과 카테고리 문자열을 카탈로그 8자리 코드로 근사 매핑(LLM 없이). 없으면 null.
export async function matchCategory(
  q: string,
  signal?: AbortSignal,
): Promise<{ code: string; label: string } | null> {
  const data = await requestJson<{
    match: { code: string; label: string } | null;
  }>(`/api/v1/categories/match?q=${encodeURIComponent(q)}`, { signal });
  return data.match;
}

export async function triggerDeepResearch(placeId: number, requestId: string) {
  const job = await requestJson<{ job_id: string; state: string; place_id: number }>(
    `/api/v1/destinations/${placeId}/deep-research`,
    {
      method: "POST",
      headers: { "Idempotency-Key": requestId },
      body: JSON.stringify({ max_sources: 8 }),
    },
  );
  if (job?.place_id !== placeId || typeof job.job_id !== "string" || !/^[1-9]\d*$/.test(job.job_id)) {
    throw new MalformedResponseError("심층 조사 작업");
  }
  return job;
}

// 반복 수집(source_target) 목록/삭제 + 작업 중지/재시작.
export async function listSourceTargets(): Promise<SourceTargetSummary[]> {
  return requestJson<SourceTargetSummary[]>("/api/v1/source-targets");
}

export async function deleteSourceTarget(
  id: number,
): Promise<{ status: string }> {
  return requestJson<{ status: string }>(`/api/v1/source-targets/${id}`, {
    method: "DELETE",
  });
}

export type StopRunResult = {
  job_id: string;
  state: "running" | "cancelled";
};

export async function stopRun(jobId: string): Promise<StopRunResult> {
  return requestJson<StopRunResult>(`/api/v1/runs/${jobId}/stop`, {
    method: "POST",
  });
}

export type DeleteRunResult = {
  job_id: string;
  deleted: true;
};

export async function deleteRun(jobId: string): Promise<DeleteRunResult> {
  return requestJson<DeleteRunResult>(`/api/v1/runs/${jobId}`, {
    method: "DELETE",
  });
}

export type RestartRunResult = {
  job_id: string;
  state: ActiveRunState;
  restart_of_run_id: string;
  created: boolean;
};

export async function restartRun(jobId: string): Promise<RestartRunResult> {
  return requestJson<RestartRunResult>(`/api/v1/runs/${jobId}/restart`, {
    method: "POST",
  });
}

export type SourceTargetUpdate = {
  query?: string;
  scanIntervalMinutes?: number;
  maxRuns?: number;
  isActive?: boolean;
  maxVideos?: number;
  defaultCategoryCode?: string;
};

export async function updateSourceTarget(
  id: number,
  input: SourceTargetUpdate,
): Promise<SourceTargetSummary> {
  return requestJson<SourceTargetSummary>(`/api/v1/source-targets/${id}`, {
    method: "PATCH",
    body: JSON.stringify({
      query: input.query,
      scan_interval_minutes: input.scanIntervalMinutes,
      max_runs: input.maxRuns,
      is_active: input.isActive,
      max_videos: input.maxVideos,
      default_category_code: input.defaultCategoryCode,
    }),
  });
}

export type CollectedVideo = {
  video_id: string;
  title: string;
  url: string;
  published_at: string | null;
  duration_seconds: number | null;
  channel_title: string | null;
};

export async function getRunVideos(jobId: string): Promise<CollectedVideo[]> {
  return requestJson<CollectedVideo[]>(`/api/v1/runs/${jobId}/videos`);
}

// 작업이 추출한 POI(확정 장소 + 검수 대기 후보). 상태에 따라 결과/검수 뷰로 이동.
export type RunPlace = {
  kind: "place" | "candidate";
  place_id: number | null;
  candidate_id: number | null;
  name: string;
  status: "confirmed" | "needs_review";
  is_domestic: boolean | null;
};

export async function getRunPlaces(jobId: string): Promise<RunPlace[]> {
  return requestJson<RunPlace[]>(`/api/v1/runs/${jobId}/places`);
}

// 단일 작업 요약(작업 상세 페이지용).
export async function getRun(jobId: string): Promise<CrawlRunSummary> {
  return requestJson<CrawlRunSummary>(`/api/v1/runs/${jobId}`);
}

// 작업의 영상별 POI 집계(자동/검수필요/수동완료).
export type RunVideoStat = {
  video_id: string;
  title: string;
  url: string;
  poi_auto: number;
  poi_needs_review: number;
  poi_resolved: number;
  poi_total: number;
};

export async function getRunVideoStats(jobId: string): Promise<RunVideoStat[]> {
  return requestJson<RunVideoStat[]>(`/api/v1/runs/${jobId}/video-stats`);
}

// 영상의 보정 자막(없으면 원본). CandidateTranscript와 동일 형태.
export async function getVideoTranscript(
  videoId: string,
): Promise<CandidateTranscript> {
  return requestJson<CandidateTranscript>(
    `/api/v1/videos/${encodeURIComponent(videoId)}/transcript`,
  );
}

export async function getSourceTargetVideos(
  id: number,
): Promise<CollectedVideo[]> {
  return requestJson<CollectedVideo[]>(`/api/v1/source-targets/${id}/videos`);
}

// 운영 상세 지표(스토리지 + DB 카운트). 백엔드 형태에 느슨하게 맞춘다.
export type MetricsSummary = {
  storage?: {
    enabled?: boolean;
    endpoint?: string;
    console_url?: string;
    retention_policy?: string;
    health?: { ok: boolean; status_code: number | null; error: string | null };
    assets?: { asset_type: string; count: number; size_bytes: number }[];
    total_objects?: number;
    total_size_bytes?: number;
  };
  database?: Record<string, number | Record<string, number>>;
  runs?: Record<string, number>;
};

export async function getMetrics(): Promise<MetricsSummary> {
  return requestJson<MetricsSummary>("/api/v1/metrics");
}

export type PlaceSearchProvider = "google" | "kakao" | "naver";

export type PlaceSearchHit = {
  provider: PlaceSearchProvider;
  native_id: string | null;
  name: string;
  address: string | null;
  road_address: string | null;
  // 일부 provider 결과는 좌표가 없을 수 있다(역/주차장/플랫폼명 등) → null 허용.
  lat: number | null;
  lon: number | null;
  category: string | null;
  storage_allowed: boolean;
  storage_block_reason: string | null;
};

export type SelectedPlaceHitEvidence = {
  provider: PlaceSearchProvider;
  native_id: string | null;
  query: string;
  searched_at: string;
  selected_at: string;
  name: string;
  address: string | null;
  road_address: string | null;
  lat: number | null;
  lon: number | null;
  category: string | null;
};

export type PlaceOpinion = {
  best_name?: string;
  lat?: number;
  lon?: number;
  category?: string;
  confidence?: number;
  reason?: string;
};

// /place-search는 이제 provider 결과만 즉시 반환한다(빠름). Gemini 의견은 별도 호출.
export type PlaceSearchResult = {
  query: string;
  searched_at: string;
  google: PlaceSearchHit[];
  kakao: PlaceSearchHit[];
  naver: PlaceSearchHit[];
  gemini?: PlaceOpinion | null;
  errors: Record<string, string>;
};

export async function searchPlaces(
  query: string,
  signal?: AbortSignal,
): Promise<PlaceSearchResult> {
  return requestJson<PlaceSearchResult>(
    `/api/v1/place-search?q=${encodeURIComponent(query)}`,
    { signal },
  );
}

export type PlaceOpinionResult = {
  gemini: PlaceOpinion | null;
  error: string | null;
};

// Gemini 의견(느릴 수 있어 provider 결과 표시 후 비동기로 호출).
export async function getPlaceOpinion(
  query: string,
  hits: PlaceSearchHit[],
  signal?: AbortSignal,
): Promise<PlaceOpinionResult> {
  return requestJson<PlaceOpinionResult>("/api/v1/place-search/opinion", {
    method: "POST",
    body: JSON.stringify({ query, hits }),
    signal,
  });
}

// ── 상세 정보 (검수 후보 / 확정 장소) ───────────────────────────────────────
export type CandidateDetail = {
  list_item: UnmatchedCandidate;
  candidate: {
    id: number;
    video_id: string;
    source_channel_id: string | null;
    source_playlist_id: string | null;
    ai_place_name: string;
    location_hint: string | null;
    candidate_category: string | null;
    candidate_category_code: string | null;
    match_status: string;
    review_state: CandidateReviewState;
    state_revision: number;
    last_client_operation_id: string | null;
    video_is_excluded: boolean;
    undo?: CandidateUndoDescriptor | null;
    confidence_score: number | null;
    grounding_status: ReviewGroundingStatus;
    is_domestic: boolean | null;
    speaker_note: string | null;
    source_kind: string | null;
    feature_export_status: string;
    timestamp_start: string | null;
    timestamp_end: string | null;
    source_text: string | null;
  };
  video: {
    video_id: string;
    title: string | null;
    url: string;
    channel_id: string | null;
    channel_title: string | null;
    source_search_query: string | null;
    published_at: string | null;
    duration_seconds: number | null;
    description: string | null;
  } | null;
  source_run: {
    id: number;
    run_type: string | null;
    run_type_label: string | null;
    state: string | null;
    model: string | null;
    created_at: string | null;
  } | null;
  provider_evidence: Record<string, unknown> | null;
  sibling_candidates: {
    id: number;
    ai_place_name: string;
    match_status: string;
    review_state: CandidateReviewState;
    candidate_category: string | null;
    place_id: number | null;
  }[];
};

export async function getCandidateDetail(id: number): Promise<CandidateDetail> {
  const detail = await requestJson<unknown>(`/api/v1/destinations/candidates/${id}/detail`);
  if (!isCandidateDetailShape(detail)) throw new MalformedResponseError("검수 후보 상세");
  return detail;
}

/** 상세 응답이 계약 모양이 아니면(예: `[]`) 화면 전체가 TypeError로 죽지 않도록 오류로 바꾼다. */
export class MalformedResponseError extends Error {
  constructor(subject: string) {
    super(`${subject} 응답 형식이 올바르지 않습니다. 잠시 후 다시 시도해 주세요.`);
    this.name = "MalformedResponseError";
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isRecordOrNull(value: unknown): boolean {
  return value === null || value === undefined || isRecord(value);
}

export function isCandidateDetailShape(value: unknown): value is CandidateDetail {
  return (
    isRecord(value) &&
    isRecord(value.list_item) &&
    isRecord(value.candidate) &&
    isRecordOrNull(value.video) &&
    isRecordOrNull(value.source_run) &&
    isRecordOrNull(value.provider_evidence) &&
    Array.isArray(value.sibling_candidates)
  );
}

export function isPlaceDetailShape(value: unknown): value is PlaceDetail {
  return (
    isRecord(value) &&
    isRecord(value.place) &&
    isRecord(value.stats) &&
    Array.isArray(value.source_videos) &&
    value.source_videos.every(
      (video) => isRecord(video) && Array.isArray(video.mentions),
    )
  );
}

export type CandidateTranscript = {
  text: string | null;
  kind: "corrected" | "raw" | null;
  video_id: string;
};

// 후보의 출처 영상 보정 자막(없으면 원본 자막). 둘 다 없으면 text/kind=null.
export async function getCandidateTranscript(
  id: number,
): Promise<CandidateTranscript> {
  return requestJson<CandidateTranscript>(
    `/api/v1/destinations/candidates/${id}/transcript`,
  );
}

export async function deleteCandidate(
  id: number,
  expectedRevision: number,
  clientOperationId: string,
  reason?: string,
): Promise<DeleteCandidateResult> {
  const params = new URLSearchParams({
    expected_revision: String(expectedRevision),
    client_operation_id: clientOperationId,
  });
  const normalizedReason = reason?.trim();
  if (normalizedReason) params.set("reason", normalizedReason);
  return requestJson<DeleteCandidateResult>(
    `/api/v1/destinations/candidates/${id}?${params.toString()}`,
    {
      method: "DELETE",
    },
  );
}

export async function reopenCandidate(
  descriptor: CandidateUndoDescriptor,
): Promise<ReopenCandidateResult> {
  return requestJson<ReopenCandidateResult>(
    `/api/v1/destinations/unmatched/${descriptor.candidate_id}/reopen`,
    {
      method: "POST",
      body: JSON.stringify({ undo_token: descriptor.token }),
    },
  );
}

export type PlaceMention = {
  timestamp_start: string | null;
  timestamp_end?: string | null;
  source_kind: string | null;
  source_text: string | null;
  speaker_note?: string | null;
};
export type PlaceDetailVideo = {
  video_id: string;
  title: string | null;
  url: string;
  channel_title: string | null;
  published_at: string | null;
  mention_count: number;
  mentions: PlaceMention[];
};
export type PlaceDetail = {
  place: {
    place_id: number;
    name: string;
    category: string | null;
    category_code_suggestion: string | null;
    sigungu_code: string | null;
    sigungu_name: string | null;
    legal_dong_code: string | null;
    legal_dong_name: string | null;
    official_address: string | null;
    road_address: string | null;
    latitude: number | null;
    longitude: number | null;
    is_geocoded: boolean;
    description: string | null;
    gemini_enriched_description: string | null;
    detailed_research_content: string | null;
  };
  stats: { mention_count: number; video_count: number; channel_count: number };
  source_videos: PlaceDetailVideo[];
};

export async function getPlaceDetail(placeId: number): Promise<PlaceDetail> {
  const detail = await requestJson<unknown>(`/api/v1/destinations/${placeId}/detail`);
  if (!isPlaceDetailShape(detail)) throw new MalformedResponseError("장소 상세");
  return detail;
}

export async function deletePlace(placeId: number): Promise<{
  deleted: boolean;
  place_id: number;
  reverted_candidates: number;
}> {
  return requestJson(`/api/v1/destinations/${placeId}`, {
    method: "DELETE",
  });
}
