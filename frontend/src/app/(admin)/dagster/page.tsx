import { redirect } from "next/navigation";

// 기존 즐겨찾기는 공용 콘솔로 보낸다. 별도의 화면이나 조회는 두지 않는다.
export default function DagsterPage() {
  redirect("/ops?view=dagster");
}
