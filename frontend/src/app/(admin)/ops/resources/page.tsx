"use client";

import { ResourceBoard, type OpsResources } from "@kor-travel/ui/ops";
import { useQuery } from "@tanstack/react-query";

import { OpsNav } from "@/components/OpsObservations";
import { readOps } from "@/lib/ops-read";

export default function OpsResourcesPage() {
  const resources = useQuery({
    queryKey: ["ops", "resources"],
    queryFn: ({ signal }) => readOps<OpsResources>("/resources", signal),
    refetchInterval: 30_000,
    retry: false,
  });
  return (
    <div className="space-y-4">
      <OpsNav active="resources" />
      <ResourceBoard
        data={resources.data?.data} meta={resources.data?.meta}
        loading={resources.isLoading} error={resources.error?.message}
        onRetry={() => void resources.refetch()}
      />
    </div>
  );
}
