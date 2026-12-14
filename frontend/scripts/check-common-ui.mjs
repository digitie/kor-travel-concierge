import { checkAdminSources } from "@kor-travel/ui/consumer-checks";

const errors = checkAdminSources({
  roots: ["src"], font: "src/app/layout.tsx", requireShell: true, disallowFloating: true,
});
if (errors.length) {
  console.error(errors.join("\n"));
  process.exitCode = 1;
} else console.log("공통 UI 소비 경계 일치");
