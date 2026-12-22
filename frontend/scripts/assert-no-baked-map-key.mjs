// build 산출물(.next 등)에 브라우저 지도 키가 박히지 않았는지 본다(T-212). 검사 본체는
// `@kor-travel/ui/assert-no-baked-map-key.mjs`이고, 여기서는 Concierge 키 이름만 고정한다.
// CI(.github/workflows/frontend.yml)와 tests/scripts/runtime-vworld-key.test.mjs가 이 경로를 부른다.
//
// 사용: KTC_VWORLD_BROWSER_KEY=<build 때 준 값> node scripts/assert-no-baked-map-key.mjs <디렉터리>...
// 종료 코드 0 = 없음, 1 = 박힘(파일 경로만 출력), 2 = 사용 오류. 값·파일 내용은 출력하지 않는다.
import { run } from "@kor-travel/ui/assert-no-baked-map-key.mjs";

process.exitCode = run(["--env", "KTC_VWORLD_BROWSER_KEY", ...process.argv.slice(2)], process.env);
