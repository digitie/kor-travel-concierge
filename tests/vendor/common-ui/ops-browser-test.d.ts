import { type Page } from "@playwright/test";
export declare function expectLogControls(page: Page): Promise<void>;
export declare function captureLogSearchPosition(page: Page, scrollY: number): Promise<(position?: {
    x: number;
    y: number;
}) => Promise<void>>;
type PageLocator<P extends Page> = ReturnType<P["getByRole"]>;
export declare function expectMobileLogDetail<P extends Page>(page: P): Promise<PageLocator<P>>;
/** 호출 목록 또는 JSON 대화상자가 현재 화면을 벗어나지 않는지 검사한다. */
export declare function expectCallLayout(root: import("@playwright/test").Locator): Promise<void>;
export declare function expectCallJson(page: Page, button: import("@playwright/test").Locator, expected: string, forbidden: RegExp): Promise<void>;
type InboundCallOptions = {
    requestId: string;
    href: string;
    expected: string;
    forbidden: RegExp;
    root?: import("@playwright/test").Locator;
};
/** 한 요청 행의 링크와 JSON이 작은 화면에서도 같은 공개 요청을 가리키는지 확인한다. */
export declare function expectInboundCall<P extends Page>(page: P, options: InboundCallOptions): Promise<PageLocator<P>>;
/** 실제 링크 이동 후 URL, 조회한 요청의 타임라인 내용과 가로 넘침을 함께 확인한다. */
export declare function expectCallTimeline(page: Page, link: import("@playwright/test").Locator, href: string, item: string | RegExp): Promise<void>;
export * from "./admin-shell-browser-test.js";
