"use client";

import { createOpsReaders } from "@kor-travel/ui/ops";
import { OpsCollectionsScreen, type OpsCollectionsView } from "@kor-travel/ui/ops-collections";
import Link from "next/link";

import { OpsAccess } from "@/components/OpsAccess";
import { collectionsHref } from "@/lib/ops-menu";
import { getOps, session } from "@/lib/ops-read";

const REQUIRED = ["collections"];
const { read } = createOpsReaders(getOps, session.invalidate);
const links = {
  list: collectionsHref,
  load: `${collectionsHref}/load`,
  detail: (name: string) => `${collectionsHref}/${encodeURIComponent(name)}`,
};

/** 반복 수집을 보기만 한다. 대상마다의 간격은 수집 화면에서 바꾼다. */
export function OpsCollections({ view }: { view: OpsCollectionsView }) {
  return (
    <OpsAccess required={REQUIRED}>
      <OpsCollectionsScreen read={read} view={view} links={links} notice={
        <p className="text-sm text-kt-text-secondary">
          대상과 간격은 <Link className="underline" href="/collect">수집</Link> 화면에서 바꿉니다. 최근 실행과 부하에는 같은 작업으로 도는
          다시 처리와 대상 확인도 들어갑니다.
        </p>
      } />
    </OpsAccess>
  );
}
