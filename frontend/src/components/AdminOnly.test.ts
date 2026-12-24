// @vitest-environment jsdom
// SPDX-License-Identifier: GPL-3.0-or-later
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { expect, it } from "vitest";

import { ADMIN_IDENTITY_KEY } from "@/lib/admin-identity";
import { AdminOnly } from "./AdminOnly";

it.each([
  [["viewer", "operator", "admin"], true],
  [["viewer", "operator"], false],
  [undefined, false],
])("권한이 %j이면 관리자 단추를 보이는지 %s", (roles, shown) => {
  const client = new QueryClient();
  if (roles) client.setQueryData(ADMIN_IDENTITY_KEY, { actor: "unit", roles });
  const html = renderToString(createElement(QueryClientProvider, { client }, createElement(AdminOnly, null, "삭제")));
  expect(html.includes("삭제")).toBe(shown);
});
