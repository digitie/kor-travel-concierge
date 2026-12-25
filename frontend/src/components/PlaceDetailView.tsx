"use client";

import type { UseMutationResult, UseQueryResult } from "@tanstack/react-query";

import type {
  CandidateTranscript,
  CrawlRunSummary,
  PlaceDetail,
  PlaceDetailVideo,
} from "@/lib/api";

import { AiSearchPanel } from "@kor-travel/ui/ai-search";
import { skipToken, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLinkIcon, Loader2Icon, Trash2Icon } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AdminOnly } from "@/components/AdminOnly";
import { DetailSection } from "@/components/detail";
import { Metric } from "@/components/panels";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  AI_SEARCH_KEY,
  ApiRequestError,
  deletePlace,
  getAiSearchSettings,
  getPlaceDetail,
  getRun,
  getVideoTranscript,
  listRunQueue,
  RUN_QUEUE_OBSERVER_OPTIONS,
  RUN_QUEUE_QUERY_KEY,
  triggerDeepResearch,
} from "@/lib/api";
import { usePersistedState } from "@/lib/use-persisted-state";
import { keyedItems } from "@/lib/keyed-items";
import {
  approximateTranscriptEvidenceScrollTop,
  cleanTranscript,
} from "@/lib/transcript";

function dateLabel(value: string | null): string {
  return value ? value.slice(0, 10) : "";
}

export function PlaceDetailView({
  placeId,
  onDeleted,
}: {
  placeId: number;
  onDeleted?: () => void;
}) {
  const queryClient = useQueryClient();
  const detailQuery = useQuery({
    queryKey: ["place-detail", placeId],
    queryFn: () => getPlaceDetail(placeId),
  });
  const detail = detailQuery.data;
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [expandedVideoId, setExpandedVideoId] = useState<string | null>(null);
  const [transcriptTab, setTranscriptTab] = useState("raw");
  const expandedVideo = useMemo(
    () =>
      detail?.source_videos.find(
        (video) => video.video_id === expandedVideoId,
      ) ?? null,
    [detail?.source_videos, expandedVideoId],
  );
  const transcriptQuery = useQuery({
    queryKey: ["video-transcript", expandedVideoId],
    queryFn: () => getVideoTranscript(expandedVideoId ?? ""),
    enabled: expandedVideoId != null,
  });
  const transcriptText = transcriptQuery.data?.text ?? "";
  const transcriptRef = useRef<HTMLPreElement>(null);
  const evidenceStart =
    expandedVideo?.mentions.find((mention) => mention.timestamp_start)
      ?.timestamp_start ?? null;
  const scrollTranscriptToEvidence = useCallback(() => {
    const element = transcriptRef.current;
    if (!element || !transcriptText) return;
    element.scrollTop = approximateTranscriptEvidenceScrollTop(
      transcriptText,
      evidenceStart,
      element.scrollHeight,
    );
  }, [evidenceStart, transcriptText]);
  const deleteMutation = useMutation({
    mutationFn: () => deletePlace(placeId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["destinations"] });
      queryClient.invalidateQueries({ queryKey: ["destination-facets"] });
      queryClient.invalidateQueries({ queryKey: ["unmatched-candidates"] });
      queryClient.removeQueries({ queryKey: ["place-detail", placeId] });
      onDeleted?.();
    },
  });
  // 자막 DOM이 붙거나 본문이 교체된 다음 근거 위치로 이동한다. 늦은 프레임은 해제한다.
  const attachTranscript = useCallback(
    (element: HTMLPreElement | null) => {
      transcriptRef.current = element;
      if (!element || !transcriptText) return;
      const frame = requestAnimationFrame(() => {
        element.scrollTop = approximateTranscriptEvidenceScrollTop(
          transcriptText,
          evidenceStart,
          element.scrollHeight,
        );
      });
      return () => {
        cancelAnimationFrame(frame);
        transcriptRef.current = null;
      };
    },
    [evidenceStart, transcriptText],
  );

  if (detailQuery.isLoading) {
    return <p className="p-2 text-sm text-muted-foreground">불러오는 중…</p>;
  }
  if (!detail) {
    return (
      <p className="p-2 text-sm text-destructive">
        {detailQuery.error?.message ?? "불러오지 못했습니다."}
      </p>
    );
  }

  const p = detail.place;
  const address = p.road_address ?? p.official_address;

  return (
    <div className="flex flex-col gap-4">
      <PlaceOverview p={p} address={address} />

      <div className="grid grid-cols-3 gap-2">
        <Metric
          size="lg"
          label="언급 횟수"
          value={detail.stats.mention_count.toLocaleString()}
        />
        <Metric
          size="lg"
          label="동영상 수"
          value={detail.stats.video_count.toLocaleString()}
        />
        <Metric
          size="lg"
          label="유튜버 수"
          value={detail.stats.channel_count.toLocaleString()}
        />
      </div>

      {p.description ? (
        <DetailSection divided title="영상 설명">
          <p className="text-xs whitespace-pre-wrap text-muted-foreground">
            {p.description}
          </p>
        </DetailSection>
      ) : null}
      {p.gemini_enriched_description ? (
        <DetailSection divided title="AI 보강 설명">
          <p className="text-xs whitespace-pre-wrap text-muted-foreground">
            {p.gemini_enriched_description}
          </p>
        </DetailSection>
      ) : null}
      <PlaceResearch
        key={placeId}
        placeId={placeId}
        content={p.detailed_research_content}
      />

      <PlaceVideoList detail={detail} setExpandedVideoId={setExpandedVideoId} />

      {expandedVideo ? (
        <PlaceVideoEvidence
          expandedVideo={expandedVideo}
          transcriptQuery={transcriptQuery}
          transcriptText={transcriptText}
          scrollTranscriptToEvidence={scrollTranscriptToEvidence}
          transcriptTab={transcriptTab}
          setTranscriptTab={setTranscriptTab}
          attachTranscript={attachTranscript}
        />
      ) : null}

      <AdminOnly>
        <PlaceLifecycleActions
          confirmDelete={confirmDelete}
          deleteMutation={deleteMutation}
          setConfirmDelete={setConfirmDelete}
        />
      </AdminOnly>
    </div>
  );
}

function researchStatus(run: CrawlRunSummary | null | undefined) {
  if (run === null) return "stale";
  if (run?.state === "failed" || run?.state === "cancelled") return "error";
  if (run?.state !== "done") return "pending";
  const result = run.result;
  if (result?.stale_input || result?.status === "stale_input" || result?.applied === false) {
    return "stale";
  }
  return "done";
}

interface PlaceResearchProps {
  placeId: number;
  content: string | null;
}

/** 유료 모델은 첫 계정만 쓴다. 설정을 읽지 못하면 단추를 두고 서버가 판단한다. */
function PlaceResearch(props: PlaceResearchProps) {
  const { data } = useQuery({
    queryKey: AI_SEARCH_KEY,
    queryFn: getAiSearchSettings,
  });
  if (!data || data.model === "default" || data.can_edit) {
    return <PlaceResearchPanel {...props} />;
  }
  return (
    <DetailSection divided title="AI 검색">
      <p className="text-xs text-muted-foreground">
        지금 고른 심층 조사 모델은 첫 관리자 계정만 쓸 수 있습니다.
      </p>
      {props.content ? (
        <p className="text-xs whitespace-pre-wrap">{props.content}</p>
      ) : null}
    </DetailSection>
  );
}

function PlaceResearchPanel({ placeId, content }: PlaceResearchProps) {
  const queryClient = useQueryClient();
  // 응답 유실 시 같은 요청 키로 복구한다. 접수 뒤에는 작업 ID만 보관한다.
  const [resume, setResume] = usePersistedState<{
    requestId?: string;
    jobId?: string;
  } | null>("ktc.place.research." + placeId, null);
  const [requested, setRequested] = useState(resume?.jobId);
  const queue = useQuery({
    queryKey: RUN_QUEUE_QUERY_KEY,
    queryFn: listRunQueue,
    ...RUN_QUEUE_OBSERVER_OPTIONS,
  });
  const queued = queue.data?.items.find(
    item => item.job_type === "deep_research" && item.target_type === "place" &&
      item.target_id === String(placeId),
  );
  const jobId = resume?.jobId ?? requested ?? queued?.job_id;
  // 삭제된 작업(404)만 복구를 끝내고, 일시적인 조회 오류는 같은 ID의 GET만 반복한다.
  const run = useQuery({
    queryKey: ["place-research", placeId, jobId],
    queryFn: typeof jobId === "string" && /^[1-9]\d*$/.test(jobId)
      ? async () => {
          let job: CrawlRunSummary;
          try {
            job = await getRun(jobId);
          } catch (error) {
            if (error instanceof ApiRequestError && error.status === 404) return null;
            throw error;
          }
          if (
            job.job_id !== jobId || job.job_type !== "deep_research" ||
            job.target_type !== "place" || job.target_id !== String(placeId)
          ) {
            throw new Error("요청한 장소의 심층 조사 작업이 아닙니다.");
          }
          return job;
        }
      : skipToken,
    refetchInterval: ({ state }) =>
      state.error || researchStatus(state.data) === "pending" ? 8_000 : false,
  });
  const status = jobId ? researchStatus(run.data) : undefined;
  const result = status === "done" ? run.data?.result : null;
  const text = result?.detailed_research_content;
  const citations = result?.citation_urls;

  useEffect(() => {
    if (!jobId || !status || status === "pending") return;
    setResume(previous => previous?.jobId === jobId ? null : previous);
    if (status === "done" || status === "stale") {
      void queryClient.invalidateQueries({ queryKey: ["place-detail", placeId] });
    }
    void queryClient.invalidateQueries({ queryKey: RUN_QUEUE_QUERY_KEY });
  }, [jobId, status, setResume, queryClient, placeId]);

  return (
    <AiSearchPanel
      status={status}
      content={typeof text === "string" ? text : content}
      sources={Array.isArray(citations) ? citations : undefined}
      disabled={status === "pending" || queue.isPending || queue.isError || !!queued}
      onSearch={async () => {
        const requestId = resume?.requestId ?? crypto.randomUUID();
        setRequested(undefined);
        setResume({ requestId });
        try {
          const job = await triggerDeepResearch(placeId, requestId);
          setRequested(job.job_id);
          setResume({ jobId: job.job_id });
        } catch (error) {
          if (error instanceof ApiRequestError && [400, 403, 404, 409, 422].includes(error.status)) {
            setResume(null);
          }
          throw error;
        } finally {
          void queryClient.invalidateQueries({ queryKey: RUN_QUEUE_QUERY_KEY });
        }
      }}
    />
  );
}

function PlaceVideoList({
  detail,
  setExpandedVideoId,
}: {
  detail: PlaceDetail;
  setExpandedVideoId: React.Dispatch<React.SetStateAction<string | null>>;
}) {
  return (
    <DetailSection
      divided
      title={`출처 동영상 · 어디에 나왔는지 (${detail.source_videos.length})`}
    >
      <div className="flex flex-col gap-2">
        {detail.source_videos.map((video) => (
          <div
            key={video.video_id}
            className="flex flex-col gap-1 rounded-lg border p-2 text-xs"
          >
            <div className="flex items-center justify-between gap-2">
              <button
                type="button"
                onClick={() => setExpandedVideoId(video.video_id)}
                aria-label={`${video.title ?? video.video_id} 출처 동영상 상세`}
                className="flex min-w-0 items-start gap-1 text-left font-medium text-primary hover:underline"
              >
                <span className="min-w-0 break-words">
                  {video.title ?? video.video_id}
                </span>
              </button>
              <Badge variant="secondary">{video.mention_count}회</Badge>
            </div>
            <p className="text-muted-foreground">
              {[video.channel_title, dateLabel(video.published_at)]
                .filter(Boolean)
                .join(" · ")}
            </p>
            {keyedItems(video.mentions, (mention) =>
              JSON.stringify([
                mention.timestamp_start,
                mention.timestamp_end,
                mention.source_kind,
                mention.source_text,
                mention.speaker_note,
              ]),
            ).map(({ item: mention, key }) => (
              <div
                key={key}
                className="border-l-2 border-muted pl-2 text-muted-foreground"
              >
                {mention.timestamp_start ? (
                  <span className="mr-1 font-medium text-foreground">
                    {mention.timestamp_start}
                  </span>
                ) : null}
                {mention.source_text ?? mention.source_kind ?? ""}
              </div>
            ))}
          </div>
        ))}
        {detail.source_videos.length === 0 ? (
          <p className="rounded-lg border p-2 text-muted-foreground">
            출처 동영상이 없습니다.
          </p>
        ) : null}
      </div>
    </DetailSection>
  );
}

function PlaceVideoEvidence({
  expandedVideo,
  transcriptQuery,
  transcriptText,
  scrollTranscriptToEvidence,
  transcriptTab,
  setTranscriptTab,
  attachTranscript,
}: {
  expandedVideo: PlaceDetailVideo;
  transcriptQuery: UseQueryResult<CandidateTranscript, Error>;
  transcriptText: string;
  scrollTranscriptToEvidence: () => void;
  transcriptTab: string;
  setTranscriptTab: React.Dispatch<React.SetStateAction<string>>;
  attachTranscript: (
    element: HTMLPreElement | null,
  ) => (() => void) | undefined;
}) {
  return (
    <DetailSection divided title="출처 동영상 상세">
      <div className="grid gap-3 lg:grid-cols-[0.85fr_1.15fr]">
        <div className="flex flex-col gap-2 rounded-lg border p-3 text-xs">
          <div className="flex items-start justify-between gap-2">
            <h5 className="min-w-0 break-words text-sm font-semibold">
              {expandedVideo.title ?? expandedVideo.video_id}
            </h5>
            <a
              href={expandedVideo.url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex shrink-0 items-center gap-1 text-primary hover:underline"
            >
              YouTube
              <ExternalLinkIcon className="size-3" />
            </a>
          </div>
          <p className="text-muted-foreground">
            {[
              expandedVideo.channel_title,
              dateLabel(expandedVideo.published_at),
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
          <div className="flex flex-col gap-1">
            {keyedItems(expandedVideo.mentions, (mention) =>
              JSON.stringify([
                mention.timestamp_start,
                mention.timestamp_end,
                mention.source_kind,
                mention.source_text,
                mention.speaker_note,
              ]),
            ).map(({ item: mention, key }) => (
              <div
                key={key}
                className="border-l-2 border-muted pl-2 text-muted-foreground"
              >
                <div className="font-medium text-foreground">
                  {[mention.timestamp_start, mention.timestamp_end]
                    .filter(Boolean)
                    .join(" ~ ") || "시간 정보 없음"}
                </div>
                <p className="whitespace-pre-wrap">
                  {mention.source_text ?? mention.source_kind ?? ""}
                </p>
                {mention.speaker_note ? (
                  <p>메모: {mention.speaker_note}</p>
                ) : null}
              </div>
            ))}
          </div>
        </div>
        <div className="flex min-w-0 flex-col gap-2">
          <div className="flex items-center justify-between gap-2">
            <h5 className="text-xs font-semibold text-muted-foreground">
              {transcriptQuery.data?.kind === "raw"
                ? "자막 (원본 — 보정본 없음)"
                : "보정 자막"}
            </h5>
            <Button
              type="button"
              size="xs"
              variant="outline"
              disabled={!transcriptText}
              onClick={scrollTranscriptToEvidence}
            >
              근거 위치로 이동
            </Button>
          </div>
          {transcriptQuery.isLoading ? (
            <p className="rounded-lg border p-2 text-xs text-muted-foreground">
              불러오는 중…
            </p>
          ) : transcriptText ? (
            <Tabs
              value={transcriptTab}
              onValueChange={(value) => setTranscriptTab(value ?? "raw")}
            >
              <TabsList className="w-full max-md:group-data-horizontal/tabs:h-auto">
                <TabsTrigger value="raw">타임스탬프 포함</TabsTrigger>
                <TabsTrigger value="clean">정리본</TabsTrigger>
              </TabsList>
              <TabsContent value="raw" className="mt-2">
                <pre
                  ref={attachTranscript}
                  className="max-h-72 overflow-y-auto rounded-lg border bg-surface-row p-2 text-xs whitespace-pre-wrap"
                >
                  {transcriptText}
                </pre>
              </TabsContent>
              <TabsContent value="clean" className="mt-2">
                <pre className="max-h-72 overflow-y-auto rounded-lg border bg-surface-row p-2 text-xs whitespace-pre-wrap">
                  {cleanTranscript(transcriptText)}
                </pre>
              </TabsContent>
            </Tabs>
          ) : (
            <p className="rounded-lg border p-2 text-xs text-muted-foreground">
              보정 자막 없음
            </p>
          )}
        </div>
      </div>
    </DetailSection>
  );
}

function PlaceOverview({
  p,
  address,
}: {
  p: {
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
  address: string | null;
}) {
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-base font-semibold">{p.name}</h3>
        {p.category ? <Badge variant="outline">{p.category}</Badge> : null}
        {p.category_code_suggestion ? (
          <Badge variant="outline">{p.category_code_suggestion}</Badge>
        ) : null}
        {p.is_geocoded ? (
          <Badge variant="secondary">지오코딩</Badge>
        ) : (
          <Badge variant="outline">좌표 없음</Badge>
        )}
      </div>
      {address ? (
        <p className="mt-1 text-sm text-muted-foreground">{address}</p>
      ) : null}
      {p.sigungu_code || p.legal_dong_code ? (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {p.sigungu_code ? (
            <Badge variant="outline">
              {p.sigungu_name ?? "시군구"} {p.sigungu_code}
            </Badge>
          ) : null}
          {p.legal_dong_code ? (
            <Badge variant="outline">
              {p.legal_dong_name ?? "법정동"} {p.legal_dong_code}
            </Badge>
          ) : null}
        </div>
      ) : null}
      {p.latitude != null && p.longitude != null ? (
        <p className="text-xs text-muted-foreground">
          {p.latitude.toFixed(5)}, {p.longitude.toFixed(5)}
        </p>
      ) : null}
    </div>
  );
}

function PlaceLifecycleActions({
  confirmDelete,
  deleteMutation,
  setConfirmDelete,
}: {
  confirmDelete: boolean;
  deleteMutation: UseMutationResult<
    { deleted: boolean; place_id: number; reverted_candidates: number },
    Error,
    void,
    unknown
  >;
  setConfirmDelete: React.Dispatch<React.SetStateAction<boolean>>;
}) {
  return (
    <div className="flex flex-col gap-2 border-t pt-3">
      {confirmDelete ? (
        <div className="flex flex-col gap-2">
          <span className="text-sm font-medium text-destructive">
            정말 삭제할까요? 이 장소를 만든 검수 후보는 검수 큐로 되돌아갑니다.
          </span>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              size="sm"
              variant="destructive"
              disabled={deleteMutation.isPending}
              onClick={() => deleteMutation.mutate()}
            >
              {deleteMutation.isPending ? (
                <Loader2Icon
                  data-icon="inline-start"
                  className="animate-spin"
                />
              ) : null}
              삭제
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => setConfirmDelete(false)}
            >
              취소
            </Button>
          </div>
        </div>
      ) : (
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => setConfirmDelete(true)}
        >
          <Trash2Icon data-icon="inline-start" />
          장소 삭제
        </Button>
      )}
      {deleteMutation.error ? (
        <p className="mt-1 text-xs text-destructive">
          {deleteMutation.error.message}
        </p>
      ) : null}
    </div>
  );
}
