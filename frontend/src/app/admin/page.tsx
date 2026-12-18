import { redirect } from "next/navigation";

/**
 * 컨시어지 관리 UI의 홈은 `/`(`(admin)` route group)다. `/admin`에는 화면이 없어, 관리 화면이 `/admin`에 있는
 * kor-travel-geo처럼 `/admin`으로 들어오면(북마크·직접 입력) 로그인 뒤 `next=/admin`으로 돌아와 404가 났다.
 * 관리 셸 레이아웃을 거치지 않도록 route group 밖에 두고 홈으로 보낸다.
 */
export default function AdminIndexPage() {
  redirect("/");
}
