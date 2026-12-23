"use client";

import type { ReactNode } from "react";

import {
  VirtualTable,
  type ColumnDef,
  type RowData,
  type VirtualTableProps,
} from "@kor-travel/ui/virtual-table";

import { HelpTip } from "@/components/HelpTip";

type LiveColumn<T extends RowData> = Pick<
  ColumnDef<T>,
  "header" | "enableSorting" | "meta"
> & {
  id: string;
  cell: (context: { row: { original: T } }) => ReactNode;
};

/**
 * 자동으로 새로 읽는 목록의 표. VirtualTable은 `columns`의 cell 함수를 컴포넌트로 그려서, 함수가 새로 만들어지면 칸을
 * 처음부터 다시 만들고 그 안에서 연 확인 창·입력 초점·처리 결과가 사라진다. 여기서는 cell을 함수로 불러 칸을 유지한다.
 * 상태가 있는 header(도움말 등)는 `DefaultCategoryHeader`처럼 모듈에 둔 컴포넌트로 넘긴다.
 */
export function LiveTable<T extends RowData>({
  columns,
  ...props
}: Omit<VirtualTableProps<T>, "columns" | "renderCell"> & {
  columns: LiveColumn<T>[];
}) {
  return (
    <VirtualTable
      {...props}
      columns={columns as ColumnDef<T>[]}
      renderCell={(original, id) =>
        columns.find((column) => column.id === id)?.cell({ row: { original } })
      }
    />
  );
}

export function DefaultCategoryHeader() {
  return (
    <span className="inline-flex items-center gap-1">
      기본 카테고리
      <HelpTip>
        새 장소의 카테고리를 자동으로 정하지 못했을 때 대신 저장할 값입니다.
        &ldquo;미분류&rdquo;는 이 값을 지정하지 않아, 자동 분류에 실패한 장소가
        카테고리 없이 검수 큐에 남는다는 뜻입니다.
      </HelpTip>
    </span>
  );
}
