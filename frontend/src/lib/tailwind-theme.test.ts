// @vitest-environment node
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import tailwindcss from "@tailwindcss/postcss";
import postcss from "postcss";
import { expect, it } from "vitest";

it("CSS 테마만으로 기존 유틸리티를 생성한다", async () => {
  const from = resolve("src/app/globals.css");
  const source = readFileSync(from, "utf8");
  expect(source).not.toMatch(/@config\s/);
  const probe = ".theme-probe { @apply text-xs rounded-control h-control duration-fast bg-brand-tint shadow-card; }";
  const result = await postcss([tailwindcss({ optimize: false })]).process(source + probe, { from });
  const rule = result.root.nodes.find((node) => node.type === "rule" && node.selector === ".theme-probe");
  expect(rule?.toString()).toContain("font-size: 0.8125rem;");
  expect(rule?.toString()).toContain("line-height: var(--tw-leading, 1.25rem);");
  expect(rule?.toString()).toContain("border-radius: var(--radius-control);");
  expect(rule?.toString()).toContain("height: var(--control-height);");
  expect(rule?.toString()).toContain("transition-duration: var(--duration-fast);");
  expect(rule?.toString()).toContain("background-color: var(--brand-tint);");
  expect(rule?.toString()).toContain("--tw-shadow: var(--shadow-card);");
});
