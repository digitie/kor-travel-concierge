"use client";

import {
  createOpsActionStateStore, FailureInbox, FailureSignatureDetail,
  type FailureInboxFilters, type OpsFailureSignature,
} from "@kor-travel/ui/ops";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { useOpsAccess, useOpsActions } from "@/components/OpsAccess";
import { readOps } from "@/lib/ops-read";

const failureHref = (signature: string) => "/ops?view=failures&signature=" + encodeURIComponent(signature);
const runHref = (run: string) => "/ops?view=dagster&run=" + encodeURIComponent(run);

export function OpsFailures({ signature }: { signature: string }) {
  const { scopeKey, capabilities } = useOpsAccess();
  const [actionStore] = useState(createOpsActionStateStore);
  const [filters, setFilters] = useState<FailureInboxFilters>({});
  const [cursor, setCursor] = useState<string | null>(null);
  const [pageSize, setPageSize] = useState(25);
  const params = new URLSearchParams({ page_size: String(pageSize) });
  if (filters.state) params.set("state", filters.state);
  if (filters.include_canceled) params.set("include_canceled", "true");
  if (cursor) params.set("cursor", cursor);
  const list = useQuery({
    queryKey: ["ops", "failures", scopeKey, "list", filters, cursor, pageSize],
    enabled: !signature,
    queryFn: ({ signal }) => readOps<{ items: OpsFailureSignature[] }>("/failures?" + params, signal),
    refetchInterval: 15_000,
    retry: false,
    gcTime: 0,
  });
  const detail = useQuery({
    queryKey: ["ops", "failures", scopeKey, "detail", signature],
    enabled: Boolean(signature),
    queryFn: async ({ signal }) => {
      const result = await readOps<OpsFailureSignature>("/failures/" + encodeURIComponent(signature), signal);
      if (result.data.signature !== signature) throw new Error("실패 식별자를 확인하세요.");
      return result;
    },
    refetchInterval: 15_000,
    retry: false,
    gcTime: 0,
  });
  const links = { signature: failureHref, run: capabilities.includes("dagster") ? runHref : undefined };
  const query = signature ? detail : list;
  const { actions, restrict } = useOpsActions(() => void query.refetch());
  const controls = { actionStore, actions: query.isError ? undefined : actions, snapshotVersion: query.dataUpdatedAt };
  function visible(item: OpsFailureSignature) {
    return restrict(capabilities.includes("logs") ? item : {
      ...item, sample_message: null, ack: item.ack && { ...item.ack, memo: null },
    });
  }
  if (signature) {
    return (
      <>
        <Link href="/ops?view=failures">실패 알림 목록</Link>
        <FailureSignatureDetail {...controls} data={detail.data ? visible(detail.data.data) : null} meta={detail.data?.meta} links={links}
          loading={detail.isLoading} error={detail.error?.message} onRetry={() => void detail.refetch()} />
      </>
    );
  }
  return (
    <FailureInbox {...controls} items={list.data?.data.items.map(visible) ?? null} meta={list.data?.meta}
      filters={filters} onFiltersChange={(next) => { setFilters(next); setCursor(null); }}
      hasPrev={cursor !== null} onFirst={() => setCursor(null)} onNext={setCursor}
      pageSize={pageSize} onPageSize={(next) => { setPageSize(next); setCursor(null); }}
      links={links} loading={list.isLoading} error={list.error?.message} onRetry={() => void list.refetch()} />
  );
}
