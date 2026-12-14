import { type Page } from "@playwright/test";
export declare function expectLogControls(page: Page): Promise<void>;
export declare function captureLogSearchPosition(page: Page, scrollY: number): Promise<(position?: {
    x: number;
    y: number;
}) => Promise<void>>;
export declare function expectMobileLogDetail(page: Page): Promise<import("playwright-core").Locator>;
