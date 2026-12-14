"use client";

import { OpsResourceScreen, type OpsResources } from "@kor-travel/ui/ops";

import { OpsAccess } from "@/components/OpsAccess";
import { readOps } from "@/lib/ops-read";

export default function OpsResourcesPage() {
  return (
    <OpsAccess required={["resources"]}>
      <div className="space-y-4">
        <OpsResourceScreen loadResources={signal => readOps<OpsResources>("/resources", signal)} />
      </div>
    </OpsAccess>
  );
}
