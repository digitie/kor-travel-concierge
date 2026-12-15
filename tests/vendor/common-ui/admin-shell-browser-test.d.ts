import { type Locator, type Page } from "@playwright/test";
/** 제목 문구와 설명은 앱이 검사한다. 본문 위치를 비교할 수 있도록 상단 바의 영역을 돌려준다. */
export declare function expectAdminShellHeader(header: Locator): Promise<{
    x: number;
    y: number;
    width: number;
    height: number;
}>;
/** 메뉴가 닫힌 상태에서 검사한다. 화면 전환 기준과 버튼의 접근성 이름은 앱이 정한다. */
export declare function expectAdminShellNavigation(page: Page, mode: "desktop" | "mobile", menuButton?: Locator): Promise<{
    rail: Locator;
    menuButton: Locator;
}>;
/** 문서 폭을 한 번에 측정한다. 스크롤바를 제외하는 검사와 고정 폭 검사도 원래 기준을 유지한다. */
export declare function expectAdminShellWidth(page: Page, { width, tolerance }?: {
    width?: number | "innerWidth" | "clientWidth";
    tolerance?: 0 | 1;
}): Promise<void>;
/** 왼쪽에서 들어오는 애니메이션이 끝난 뒤 너비를 확인한다. */
export declare function expectAdminDrawerLeft(drawer: Locator, maxWidth?: number): Promise<void>;
/** 닫는 동작과 라우팅 대기는 호출자가 맡는다. 숨김과 선택 결과 0건을 구분한다. */
export declare function expectAdminDrawerClosed(drawer: Locator, state: "hidden" | "absent", focusTarget?: Locator): Promise<void>;
