// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors

/** 관리 셸, 로그인, 첫 비밀번호 화면이 함께 쓰는 이름과 메뉴 색. 세 화면이 어긋나지 않게 여기서만 정한다. */
export const ADMIN_BRAND = { brand: "Travel Concierge", railService: "concierge" } as const;

/** 로그인과 첫 비밀번호 화면의 바탕. 관리 셸과 같은 색 변수를 쓴다. */
export const ADMIN_SURFACE_CLASS = "concierge-admin-shell";
