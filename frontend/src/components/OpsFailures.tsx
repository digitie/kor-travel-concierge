"use client";

import {
  FailureInbox, FailureSignatureDetail,
  type FailureInboxFilters, type OpsFailureSignature,
} from "@kor-travel/ui/ops";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { readOps } from "@/lib/ops-read";

const failureHref = (signature: string) => "/ops?view=failures&signature=" + encodeURIComponent(signature);
const runHref = (run: string) => "/ops?view=dagster&run=" + encodeURIComponent(run);

export function OpsFailures({ signature }: { signature: string }) {
  const [filters, setFilters] = useState<FailureInboxFilters>({});
  const [cursor, setCursor] = useState<string | null>(null);
  const [pageSize, setPageSize] = useState(25);
  const params = new URLSearchParams({ page_size: String(pageSize) });
  if (filters.state) params.set("state", filters.state);
  if (filters.include_canceled) params.set("include_canceled", "true");
  if (cursor) params.set("cursor", cursor);
  const list = useQuery({
    queryKey: ["ops", "failures", "list", filters, cursor, pageSize],
    enabled: !signature,
    queryFn: ({ signal }) => readOps<{ items: OpsFailureSignature[] }>("/failures?" + params, signal),
    refetchInterval: 15_000,
    retry: false,
    gcTime: 0,
  });
  const detail = useQuery({
    queryKey: ["ops", "failures", "detail", signature],
    enabled: Boolean(signature),
    queryFn: ({ signal }) => readOps<OpsFailureSignature>(
      "/failures/" + encodeURIComponent(signature), signal,
    ),
    refetchInterval: 15_000,
    retry: false,
    gcTime: 0,
  });
  const links = { signature: failureHref, run: runHref };
  if (signature) {
    return (
      <>
        <Link href="/ops?view=failures">실패 알림 목록</Link>
        <FailureSignatureDetail data={detail.data?.data ?? null} meta={detail.data?.meta} links={links}
          loading={detail.isLoading} error={detail.error?.message} onRetry={() => void detail.refetch()} />
      </>
    );
  }
  return (
    <FailureInbox items={list.data?.data.items ?? null} meta={list.data?.meta}
      filters={filters} onFiltersChange={(next) => { setFilters(next); setCursor(null); }}
      hasPrev={cursor !== null} onFirst={() => setCursor(null)} onNext={setCursor}
      pageSize={pageSize} onPageSize={(next) => { setPageSize(next); setCursor(null); }}
      links={links} loading={list.isLoading} error={list.error?.message} onRetry={() => void list.refetch()} />
  );
}
