import { OpsObservations } from "@/components/OpsObservations";

export default async function OpsPage({
  searchParams,
}: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { view, request, call, run } = await searchParams;
  const selected = view === "calls" || view === "timeline" || view === "call" || view === "dagster" ? view : "logs";
  return (
    <OpsObservations view={selected} requestId={typeof request === "string" ? request : ""}
      callId={typeof call === "string" ? call : ""} runId={typeof run === "string" ? run : ""} />
  );
}
