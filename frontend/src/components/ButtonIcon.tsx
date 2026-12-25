import { Loader2Icon, type LucideIcon } from "lucide-react";

/** 단추 앞의 아이콘. 공용 `Button`의 `loading`은 단추를 흐리지 않으므로 진행 중임을 도는 표시로 보인다. */
export function ButtonIcon({
  loading,
  icon: Icon,
}: {
  loading: boolean;
  icon?: LucideIcon;
}) {
  if (loading)
    return <Loader2Icon data-icon="inline-start" className="animate-spin" />;
  return Icon ? <Icon data-icon="inline-start" /> : null;
}
