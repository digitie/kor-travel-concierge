"use client";

import { ErrorText } from "@kor-travel/ui/request-id-note";
import { OpsToneBadge } from "@kor-travel/ui/ops";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ListChecksIcon, PencilIcon, Trash2Icon, ZapIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { AdminOnly } from "@/components/AdminOnly";
import { ConfirmActionButton } from "@/components/ConfirmActionButton";
import { HarvestConsole } from "@/components/HarvestConsole";
import { JobDetailDialog } from "@/components/JobDetailDialog";
import { DefaultCategoryHeader, LiveTable } from "@/components/LiveTable";
import { EmptyState, PanelHeader } from "@/components/panels";
import { RecurringEditDialog } from "@/components/RecurringEditDialog";
import {
  ACTION_BUTTON_WIDTH_CLASS,
  RunActionButtons,
} from "@/components/RunActionButtons";
import { ButtonIcon } from "@/components/ButtonIcon";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  ApiRequestError,
  deleteSourceTarget,
  listOneTimeHarvestRuns,
  listRunQueue,
  listSourceTargets,
  RUN_QUEUE_OBSERVER_OPTIONS,
  RUN_QUEUE_QUERY_KEY,
  runSourceTargetNow,
  triggerPoiBatch,
  type CrawlRunSummary,
  type SourceTargetSummary,
} from "@/lib/api";
import { crawlRunStatus } from "@/lib/crawl-run-status";
import {
  categoryDisplayLabel,
  jobTypeDisplayLabel,
  targetTypeDisplayLabel,
} from "@/lib/display-labels";
import {
  formatDateTime,
  formatDateTimeShort,
  formatTime,
  intervalLabel,
} from "@/lib/format";

/** 지금 처리 중인 요청의 입력. 진행 중이 아니면 undefined다. */
function pendingInput<T>(mutation: { isPending: boolean; variables?: T }) {
  return mutation.isPending ? mutation.variables : undefined;
}

export function CollectWorkspace() {
  const queryClient = useQueryClient();
  const [detailTarget, setDetailTarget] = useState<SourceTargetSummary | null>(
    null,
  );
  const [editTarget, setEditTarget] = useState<SourceTargetSummary | null>(
    null,
  );
  const [targetActionError, setTargetActionError] = useState<string | null>(
    null,
  );

  const runQueueQuery = useQuery({
    queryKey: RUN_QUEUE_QUERY_KEY,
    queryFn: listRunQueue,
    ...RUN_QUEUE_OBSERVER_OPTIONS,
  });
  const sourceTargetsQuery = useQuery({
    queryKey: ["source-targets"],
    queryFn: listSourceTargets,
    refetchInterval: 15_000,
  });
  // 반복 등록 없이 실행한(source_target_id가 없는) 최근 harvest — "반복 검색"을
  // 켜지 않은 1회성 수집은 source_targets에 남지 않아 위 목록에 보이지 않는다.
  // 서버가 대상별 최신 1건만 이미 걸러 돌려준다(listOneTimeHarvestRuns 참고 —
  // 반복 대상 실행과 페이지 예산을 공유하지 않도록 별도 endpoint를 쓴다).
  const oneTimeRunsQuery = useQuery({
    queryKey: ["runs", "one-time-harvest"],
    queryFn: () => listOneTimeHarvestRuns({ limit: 20 }),
    refetchInterval: 15_000,
  });

  const invalidateJobs = () => {
    queryClient.invalidateQueries({ queryKey: ["runs"] });
    queryClient.invalidateQueries({ queryKey: RUN_QUEUE_QUERY_KEY });
  };
  const poiBatchMutation = useMutation({
    mutationFn: triggerPoiBatch,
    onSuccess: invalidateJobs,
  });
  const deleteTargetMutation = useMutation({
    mutationFn: deleteSourceTarget,
    onMutate: () => setTargetActionError(null),
    onSuccess: (_, targetId) => {
      if (detailTarget?.id === targetId) setDetailTarget(null);
      if (editTarget?.id === targetId) setEditTarget(null);
      queryClient.invalidateQueries({ queryKey: ["source-targets"] });
    },
    onError: (error, targetId) => {
      setTargetActionError(error.message);
      // 다른 탭/사용자가 먼저 삭제한 404는 실패가 아니라 목록이 이미 바뀐 상태다.
      // 다음 15초 polling을 기다리지 않고 현재 모달과 캐시를 즉시 정리한다.
      if (error instanceof ApiRequestError && error.status === 404) {
        if (detailTarget?.id === targetId) setDetailTarget(null);
        if (editTarget?.id === targetId) setEditTarget(null);
        queryClient.invalidateQueries({ queryKey: ["source-targets"] });
      }
    },
  });
  const runNowMutation = useMutation({
    mutationFn: ({ id, force }: { id: number; force: boolean }) =>
      runSourceTargetNow(id, force),
    onSuccess: () => {
      invalidateJobs();
      queryClient.invalidateQueries({ queryKey: ["source-targets"] });
    },
  });

  const oneTimeRuns = oneTimeRunsQuery.data ?? [];

  const queueRuns = runQueueQuery.data?.items ?? [];
  const activeRun =
    queueRuns.find((run) => run.state.toLowerCase() === "running") ??
    queueRuns.find((run) => run.state.toLowerCase() === "pending") ??
    null;
  const activeCount =
    (runQueueQuery.data?.running_count ?? 0) +
    (runQueueQuery.data?.pending_count ?? 0);

  return (
    <div className="flex h-full min-h-0 w-full min-w-0 flex-col overflow-hidden border-y border-border bg-card lg:rounded-panel lg:border">
      <div className="grid min-h-0 shrink-0 grid-cols-1 border-b border-border lg:h-80 lg:grid-cols-[minmax(0,1.7fr)_minmax(20rem,1fr)] lg:overflow-hidden">
        <div className="min-h-0 bg-surface-row lg:overflow-y-auto lg:border-r lg:border-border">
          <HarvestConsole />
        </div>
        <div className="flex min-h-0 flex-col bg-card lg:overflow-y-auto">
          <ActiveRunSummary
            run={activeRun}
            activeCount={activeCount}
            errorMessage={runQueueQuery.error?.message ?? null}
          />
          <div className="flex flex-col gap-1.5 border-t border-border bg-surface-subtle p-3">
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="w-full"
              loading={poiBatchMutation.isPending}
              onClick={() => poiBatchMutation.mutate()}
            >
              <ButtonIcon loading={poiBatchMutation.isPending} icon={ListChecksIcon} />
              미처리 영상 POI 추출(묶음)
            </Button>
            <PoiBatchFeedback
              data={poiBatchMutation.data}
              error={poiBatchMutation.error}
            />
          </div>
        </div>
      </div>
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
        {oneTimeRuns.length > 0 || oneTimeRunsQuery.error ? (
          <div className="max-h-56 shrink-0 overflow-y-auto border-b border-border">
            <OneTimeJobsPanel
              runs={oneTimeRuns}
              errorMessage={oneTimeRunsQuery.error?.message ?? null}
            />
          </div>
        ) : null}
        <JobsPanel
          targets={sourceTargetsQuery.data ?? []}
          errorMessage={
            targetActionError ?? sourceTargetsQuery.error?.message ?? null
          }
          onRunNow={(id, force) => runNowMutation.mutate({ id, force })}
          onDetailTarget={setDetailTarget}
          onEditTarget={setEditTarget}
          onDeleteTarget={(id) => deleteTargetMutation.mutate(id)}
          deletingTargetId={pendingInput(deleteTargetMutation)}
          runningTargetId={pendingInput(runNowMutation)?.id}
        />
      </div>

      <JobDetailDialog
        target={detailTarget}
        onClose={() => setDetailTarget(null)}
      />
      <RecurringEditDialog
        target={editTarget}
        onClose={() => setEditTarget(null)}
      />
    </div>
  );
}

// ─── labels ───────────────────────────────────────────────────────────────

function runTargetValue(run: CrawlRunSummary): string {
  return run.target_label ?? run.target_id ?? "-";
}

function latestRunLog(run: CrawlRunSummary) {
  return run.status_logs.at(-1)?.message ?? null;
}

// ─── panels ───────────────────────────────────────────────────────────────

// 진행 패널 축소(T-192): 현재 작업 요약 1줄 + /jobs 링크. 상세·중지·재시작 액션은
// /jobs 인덱스로 이동해 수집 화면은 등록만 담당한다.
function ActiveRunSummary({
  run,
  activeCount,
  errorMessage,
}: {
  run: CrawlRunSummary | null;
  activeCount: number;
  errorMessage: string | null;
}) {
  return (
    <section
      aria-label="진행 중 작업"
      className="flex flex-col gap-2 border-t p-3"
    >
      <PanelHeader
        title="진행 중 작업"
        count={activeCount}
        icon={<ListChecksIcon className="size-4 text-muted-foreground" />}
      />
      {errorMessage ? (
        <p role="alert" className="text-xs text-destructive">
          <ErrorText>{errorMessage}</ErrorText>
        </p>
      ) : null}
      <div className="flex items-center justify-between gap-2">
        {run ? (
          <div className="flex min-w-0 flex-1 items-center gap-2">
            <OpsToneBadge entry={crawlRunStatus(run)} />
            <div className="flex min-w-0 flex-col">
              <span className="truncate text-xs font-bold leading-snug">
                {runTargetValue(run)}
                <span className="ml-1 font-normal text-text-secondary">
                  · {run.job_type_label ?? jobTypeDisplayLabel(run.job_type)}
                </span>
              </span>
              <span className="truncate text-2xs text-text-secondary">
                {run.current_message ??
                  latestRunLog(run) ??
                  "상세 로그 대기 중"}
              </span>
            </div>
          </div>
        ) : (
          <span className="text-xs text-text-secondary">
            실행 중이거나 대기 중인 작업이 없습니다.
          </span>
        )}
        <Link
          href="/jobs"
          className={`${buttonVariants({ variant: "outline", size: "xs" })} shrink-0`}
        >
          작업 보기
        </Link>
      </div>
    </section>
  );
}

// "반복 검색"을 켜지 않고 실행한 최근 1회성 harvest 목록. source_targets에 남지
// 않아 예전에는 이 화면에서 완전히 사라졌다 — 대상별 최신 1건만 보여주고 같은
// 입력으로 바로 재실행("다시 시작")할 수 있게 한다.
function OneTimeJobsPanel({
  runs,
  errorMessage,
}: {
  runs: CrawlRunSummary[];
  errorMessage: string | null;
}) {
  return (
    <section aria-label="최근 1회성 수집" className="flex flex-col gap-3 pt-3">
      <div className="px-3">
        <PanelHeader title="최근 1회성 수집" count={runs.length} />
      </div>
      {errorMessage ? (
        <p role="alert" className="px-3 text-xs text-destructive">
          <ErrorText>{errorMessage}</ErrorText>
        </p>
      ) : null}
      {runs.length > 0 ? (
        <LiveTable
          ariaLabel="최근 1회성 수집"
          data={runs}
          getRowId={(run) => String(run.job_id)}
          columns={[
            {
              id: "column-0",
              header: () => <>대상</>,
              enableSorting: false,
              meta: { cellClassName: undefined, headerClassName: undefined },
              cell: ({ row: { original: run } }) => (
                <>
                  <div className="flex max-w-[18rem] flex-col gap-1 whitespace-normal">
                    <span className="text-2xs font-bold text-text-secondary">
                      {run.target_type_label ??
                        targetTypeDisplayLabel(run.target_type)}
                    </span>
                    <span className="font-bold leading-snug">
                      {runTargetValue(run)}
                    </span>
                  </div>
                </>
              ),
            },
            {
              id: "column-1",
              header: () => <>상태</>,
              enableSorting: false,
              meta: { cellClassName: undefined, headerClassName: undefined },
              cell: ({ row: { original: run } }) => (
                <>
                  <OpsToneBadge entry={crawlRunStatus(run)} />
                </>
              ),
            },
            {
              id: "column-2",
              header: () => <>최근 실행</>,
              enableSorting: false,
              meta: { cellClassName: undefined, headerClassName: undefined },
              cell: ({ row: { original: run } }) => (
                <>
                  <span className="text-xs text-text-secondary">
                    {formatDateTimeShort(run.finished_at ?? run.created_at)}
                  </span>
                </>
              ),
            },
            {
              id: "column-3",
              header: () => <>액션</>,
              enableSorting: false,
              meta: {
                cellClassName: undefined,
                headerClassName: "text-right",
              },
              cell: ({ row: { original: run } }) => (
                <>
                  <div className="flex flex-wrap items-start justify-end gap-1">
                    <Link
                      href={`/jobs/${run.job_id}`}
                      className={`${buttonVariants({ variant: "outline", size: "xs" })} ${ACTION_BUTTON_WIDTH_CLASS}`}
                    >
                      상세
                    </Link>
                    <RunActionButtons run={run} />
                  </div>
                </>
              ),
            },
          ]}
          stickyHeader
          manualSorting
        />
      ) : (
        <div className="px-3">
          <EmptyState>
            최근 1회성 수집 이력이 없습니다. &ldquo;반복 검색&rdquo;을 끄고
            수집을 시작하면 여기 표시됩니다.
          </EmptyState>
        </div>
      )}
    </section>
  );
}

function JobsPanel({
  targets,
  errorMessage,
  onRunNow,
  onDetailTarget,
  onEditTarget,
  onDeleteTarget,
  deletingTargetId,
  runningTargetId,
}: {
  targets: SourceTargetSummary[];
  errorMessage: string | null;
  onRunNow: (id: number, force: boolean) => void;
  onDetailTarget: (target: SourceTargetSummary) => void;
  onEditTarget: (target: SourceTargetSummary) => void;
  onDeleteTarget: (id: number) => void;
  /** 지금 처리 중인 대상. 다른 줄의 같은 단추는 그동안 막는다. */
  deletingTargetId: number | undefined;
  runningTargetId: number | undefined;
}) {
  // #7: "지금 실행" 클릭 시 강제 다운로드 여부를 묻는 다이얼로그.
  const [runNowTarget, setRunNowTarget] = useState<SourceTargetSummary | null>(
    null,
  );
  const [runNowForce, setRunNowForce] = useState(false);
  return (
    <section
      aria-label="반복 작업"
      className="flex min-h-0 flex-1 flex-col gap-3 pt-3"
    >
      <div className="px-3">
        <PanelHeader title="반복 작업" count={targets.length} />
      </div>
      {errorMessage ? (
        <p role="alert" className="px-3 text-xs text-destructive">
          <ErrorText>{errorMessage}</ErrorText>
        </p>
      ) : null}
      {targets.length > 0 ? (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <LiveTable
            ariaLabel="반복 작업"
            data={targets}
            getRowId={(target) => String(target.id)}
            columns={[
              {
                id: "column-0",
                header: () => <>대상</>,
                enableSorting: false,
                meta: { cellClassName: undefined, headerClassName: undefined },
                cell: ({ row: { original: target } }) => (
                  <>
                    <button
                      type="button"
                      className="flex w-full min-w-0 max-w-[18rem] flex-col gap-1 text-left"
                      title={target.target_label ?? target.display_name ?? target.source_value}
                      onClick={() => onDetailTarget(target)}
                    >
                      <span className="truncate text-2xs font-bold text-text-secondary">
                        {target.target_type_label ??
                          targetTypeDisplayLabel(target.target_type)}
                      </span>
                      <span className="truncate font-bold leading-snug">
                        {target.target_label ??
                          target.display_name ??
                          target.source_value}
                      </span>
                    </button>
                  </>
                ),
              },
              {
                id: "column-1",
                header: () => <>주기</>,
                enableSorting: false,
                meta: { cellClassName: undefined, headerClassName: undefined },
                cell: ({ row: { original: target } }) => (
                  <>
                    <div className="flex flex-col text-xs">
                      <span>{intervalLabel(target.scan_interval_minutes)}</span>
                      <span className="text-2xs text-text-secondary">
                        회당 {target.max_videos ?? "-"}개
                      </span>
                    </div>
                  </>
                ),
              },
              {
                id: "column-2",
                header: DefaultCategoryHeader,
                enableSorting: false,
                meta: { cellClassName: undefined, headerClassName: undefined },
                cell: ({ row: { original: target } }) => (
                  <>
                    <Badge variant="outline">
                      {categoryDisplayLabel(
                        target.default_category_label ??
                          target.default_category_code,
                      )}
                    </Badge>
                  </>
                ),
              },
              {
                id: "column-3",
                header: () => <>누적</>,
                enableSorting: false,
                meta: { cellClassName: undefined, headerClassName: undefined },
                cell: ({ row: { original: target } }) => (
                  <>
                    <div className="flex flex-col text-xs">
                      <span>
                        {target.max_runs === 0
                          ? `무한 (${target.run_count}회)`
                          : `${target.run_count}/${target.max_runs}회`}
                      </span>
                      <span className="text-2xs text-text-secondary">
                        최근 {formatTime(target.last_crawled_at)}
                      </span>
                    </div>
                  </>
                ),
              },
              {
                id: "column-4",
                header: () => <>일정</>,
                enableSorting: false,
                meta: { cellClassName: undefined, headerClassName: undefined },
                cell: ({ row: { original: target } }) => (
                  <>
                    <div className="flex flex-col text-2xs text-text-secondary">
                      <span>다음 {formatDateTime(target.next_crawl_at)}</span>
                      <span>스캔 {formatDateTime(target.last_scan_at)}</span>
                    </div>
                  </>
                ),
              },
              {
                id: "column-5",
                header: () => <>상태</>,
                enableSorting: false,
                meta: { cellClassName: undefined, headerClassName: undefined },
                cell: ({ row: { original: target } }) => (
                  <>
                    <div className="flex max-w-[14rem] flex-col gap-1 whitespace-normal">
                      {/* 작업 상세(JobDetailView)와 같은 라벨·tone. */}
                      <OpsToneBadge
                        entry={
                          target.is_active
                            ? { label: "활성", tone: "success" }
                            : { label: "중지", tone: "neutral" }
                        }
                      />
                      {target.last_scan_error ? (
                        <span className="line-clamp-2 text-2xs text-destructive">
                          {target.last_scan_error}
                        </span>
                      ) : (
                        <span className="text-2xs text-text-secondary">
                          실패 {target.scan_failure_count}회
                        </span>
                      )}
                    </div>
                  </>
                ),
              },
              {
                id: "column-6",
                header: () => <>액션</>,
                enableSorting: false,
                meta: {
                  cellClassName: undefined,
                  headerClassName: "text-right",
                },
                cell: ({ row: { original: target } }) => (
                  <>
                    <div className="flex flex-wrap items-start justify-end gap-1">
                      <Button
                        type="button"
                        size="xs"
                        className={ACTION_BUTTON_WIDTH_CLASS}
                        loading={runningTargetId === target.id}
                        disabled={runningTargetId !== undefined}
                        onClick={() => {
                          setRunNowForce(false);
                          setRunNowTarget(target);
                        }}
                      >
                        <ButtonIcon loading={runningTargetId === target.id} icon={ZapIcon} />
                        실행
                      </Button>
                      <Button
                        type="button"
                        size="xs"
                        variant="outline"
                        className={ACTION_BUTTON_WIDTH_CLASS}
                        onClick={() => onEditTarget(target)}
                      >
                        <PencilIcon data-icon="inline-start" />
                        수정
                      </Button>
                      <AdminOnly>
                        <ConfirmActionButton
                          title={`${target.target_label ?? target.display_name ?? target.source_value} 반복 작업을 삭제할까요?`}
                          description="예약된 반복 수집이 중단됩니다. 이미 수집한 영상과 장소는 남습니다."
                          confirmLabel="삭제"
                          onConfirm={() => onDeleteTarget(target.id)}
                          trigger={
                            <Button
                              type="button"
                              size="xs"
                              variant="destructive"
                              className={ACTION_BUTTON_WIDTH_CLASS}
                              loading={deletingTargetId === target.id}
                              disabled={deletingTargetId !== undefined}
                              aria-label={`${target.target_label ?? target.display_name ?? target.source_value} 반복 삭제`}
                            >
                              <ButtonIcon loading={deletingTargetId === target.id} icon={Trash2Icon} />
                              삭제
                            </Button>
                          }
                        />
                      </AdminOnly>
                    </div>
                  </>
                ),
              },
            ]}
            stickyHeader
            manualSorting
          />
        </div>
      ) : (
        <div className="px-3">
          <EmptyState>
            반복 수집 중인 작업이 없습니다. 수집 시작 시 &ldquo;반복
            검색&rdquo;을 켜면 등록됩니다.
          </EmptyState>
        </div>
      )}
      <Dialog
        open={runNowTarget != null}
        onOpenChange={(next) => !next && setRunNowTarget(null)}
      >
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle>지금 실행</DialogTitle>
            <DialogDescription>
              {runNowTarget?.display_name ?? runNowTarget?.source_value}
            </DialogDescription>
          </DialogHeader>
          <label className="flex items-center gap-2 text-sm font-medium">
            <Checkbox
              checked={runNowForce}
              onCheckedChange={(checked) => setRunNowForce(Boolean(checked))}
            />
            강제 다운로드 (전체 재수집)
          </label>
          <p className="text-xs text-muted-foreground">
            체크하면 이미 본 영상 이후만 받는 증분 수집 대신 처음부터 다시
            받습니다.
          </p>
          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="outline">
                취소
              </Button>
            </DialogClose>
            <Button
              type="button"
              disabled={runningTargetId !== undefined}
              onClick={() => {
                if (runNowTarget) onRunNow(runNowTarget.id, runNowForce);
                setRunNowTarget(null);
              }}
            >
              실행
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  );
}

function PoiBatchFeedback({
  data,
  error,
}: {
  data: Awaited<ReturnType<typeof triggerPoiBatch>> | undefined;
  error: Error | null;
}) {
  return (
    <>
      {" "}
      {data ? (
        <p className="text-xs text-muted-foreground">
          영상 {data.videos}개를 {data.enqueued_jobs}개 작업으로 등록했습니다.
        </p>
      ) : error ? (
        <p className="text-xs text-destructive"><ErrorText>{error.message}</ErrorText></p>
      ) : null}
    </>
  );
}
