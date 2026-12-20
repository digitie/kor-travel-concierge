import { createElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";

import { ADMIN_IDENTITY_KEY } from "@/lib/admin-identity";
import { ApiTestPanel } from "./ApiTestPanel";

function page(actor: string, roles: string[]) {
  const client = new QueryClient();
  client.setQueryData(ADMIN_IDENTITY_KEY, { actor, roles });
  return renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(ApiTestPanel)));
}

it("조회 역할에는 공급 요청만 열고 계정이 없으면 요청 도구를 닫는다", () => {
  const viewer = page("ops", ["viewer"]);
  expect(viewer).toContain("공급 검증");
  expect(viewer).not.toContain("여행 데이터베이스");
  expect(page("ops", ["admin"])).toContain("여행 데이터베이스");
  expect(page(" ", ["admin"])).not.toContain("공급 검증");
});
