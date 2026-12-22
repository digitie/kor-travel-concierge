// 브라우저 지도용 VWorld 키는 build가 아니라 UI 서버 **실행 시** env에서 읽는다(T-212).
// 판정·경고 문구는 `@kor-travel/ui/vworld-key`가 맡고, 여기에는 Concierge가 쓰는 env 이름만 둔다.
// `NEXT_PUBLIC_*`는 `next build`가 값을 번들에 박으므로 쓰지 않는다. 값은 인증된 관리자 화면의 서버 렌더
// 결과로만 브라우저에 간다((admin)/layout.tsx). 어디에도 값을 로그로 남기지 않는다.
import {
  readVWorldBrowserKey as readKey,
  vworldBrowserKeyWarning as warning,
  type VWorldBrowserKey,
} from "@kor-travel/ui/vworld-key";

export const VWORLD_BROWSER_KEY_ENV = "KTC_VWORLD_BROWSER_KEY";

export function readVWorldBrowserKey(
  env: Readonly<Record<string, string | undefined>> = process.env,
): VWorldBrowserKey {
  return readKey(env, VWORLD_BROWSER_KEY_ENV);
}

// 서버 기동 경고 문구. 키 값은 싣지 않는다(이름과 상태만).
export function vworldBrowserKeyWarning(result: VWorldBrowserKey): string | null {
  return warning(result, { envName: VWORLD_BROWSER_KEY_ENV, label: "ktc-ui" });
}
