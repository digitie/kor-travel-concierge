import type { OpsEnvelope } from "@kor-travel/ui/ops";
import { readRequestId, withRequestId } from "@kor-travel/ui/request-id";
import { z } from "zod";

const id = z.string().min(1);
const run = z.object({ run_id: id, job_key: id, status: id });
export const dagsterData = {
  catalog: z.object({
    locations: z.array(z.object({
      name: id,
      jobs: z.array(z.object({
        name: id, job_key: id, last_runs: z.array(z.object({ run_id: id, status: id })),
        stats_7d: z.object({ runs: z.number() }), schedule_names: z.array(id),
      })),
    })).min(1),
  }),
  runs: z.object({ items: z.array(run) }),
  schedules: z.object({ items: z.array(z.object({ name: id, kind: id, status: id, flags: z.object({}) })) }),
  detail: z.object({
    run: run.extend({ max_runtime_ms: z.number().positive().nullable(), tags: z.record(id, z.string()) }),
    steps: z.array(z.object({ step_key: id, status: id })), allowed_actions: z.array(z.unknown()),
  }),
  events: z.object({ items: z.array(z.object({ log_id: id, level: id, message: z.string() })) }),
};

export const DAGSTER_ACCESS_MESSAGE = "관리자 권한과 실행의 존재 여부를 확인하세요.";
export class DagsterAccessError extends Error { readonly status = 403; }

export function nativeLink(header: string | null) {
  const href = header?.match(/^<(https?:\/\/[^<>\s]+)>; rel="alternate"$/)?.[1];
  if (!href || !URL.canParse(href)) return;
  const url = new URL(href);
  if (!url.username && !url.password && !url.search && !url.hash) return url.href;
}

export async function readDagster<T>(path: string, shape: z.ZodType, signal: AbortSignal) {
  const response = await fetch("/api/v1/admin/ops/dagster/" + path, {
    cache: "no-store", signal: AbortSignal.any([signal, AbortSignal.timeout(15_000)]),
  });
  if ([401, 403, 404].includes(response.status)) {
    throw new DagsterAccessError(withRequestId(DAGSTER_ACCESS_MESSAGE, readRequestId(await response.json().catch(() => null), response.headers)));
  }
  if (!response.ok) {
    throw new Error(withRequestId("Dagster 조회 실패", readRequestId(await response.json().catch(() => null), response.headers)));
  }
  const body: OpsEnvelope<T> = await response.json();
  // 공용 계약에 선택 필드가 추가되어도 보존하고 화면에 필요한 구조는 교체 전에 검사한다.
  z.object({ data: shape, meta: z.object({ request_id: id, duration_ms: z.number() }) }).parse(body);
  return { ...body, native: nativeLink(response.headers.get("Link")) };
}
