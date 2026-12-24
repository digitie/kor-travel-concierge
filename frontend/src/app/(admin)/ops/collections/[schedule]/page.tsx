import { OpsCollections } from "@/components/OpsCollections";

export default async function CollectionPage({ params }: { params: Promise<{ schedule: string }> }) {
  const { schedule } = await params;
  return <OpsCollections view={{ name: "detail", schedule: decodeURIComponent(schedule) }} />;
}
