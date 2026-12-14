import Link from "next/link";
import { HelpTip } from "@/components/HelpTip";
import { createStatStrip } from "@kor-travel/ui/stat-strip";
export const StatStrip = createStatStrip({
  Link,
  HelpTip,
  formatCount: (n) => n?.toLocaleString() ?? "—",
  classes: {
    grid: "grid grid-cols-[repeat(auto-fit,minmax(9rem,1fr))] gap-y-4 [&>*:not(:first-child)]:border-l [&>*:not(:first-child)]:border-border max-sm:grid-cols-1 max-sm:gap-y-3 max-sm:[&>*:not(:first-child)]:border-l-0 max-sm:[&>*:not(:first-child)]:border-t max-sm:[&>*:not(:first-child)]:pt-3",
    item: "flex min-w-0 flex-col gap-1 px-4 first:pl-0 max-sm:px-0",
    link: "rounded-control no-underline underline-offset-4 hover:text-text-primary hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus max-md:inline-flex max-md:items-center",
    label: "min-w-0 break-words",
    number: "min-w-0 break-keep [overflow-wrap:anywhere]",
    value:
      "flex min-w-0 flex-wrap items-baseline gap-x-1 font-semibold tabular-nums text-text-primary",
  },
});
export type { StatStripItem, StatStripProps } from "@kor-travel/ui/stat-strip";
