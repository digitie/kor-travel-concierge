import type { OpsEnvelope } from "@kor-travel/ui/ops";

export async function readOps<T>(path: string, signal: AbortSignal): Promise<OpsEnvelope<T>> {
  const response = await fetch("/api/v1/admin/ops" + path, { cache: "no-store", signal });
  if (!response.ok) throw new Error("운영 정보를 읽지 못했습니다 (HTTP " + response.status + ")");
  return response.json();
}
