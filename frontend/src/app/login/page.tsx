// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
import { sanitizeLocalPath } from "@kor-travel/ui/navigation";

import { LoginForm } from "@/components/LoginForm";

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ next?: string | string[] }> }) {
  const query = await searchParams;
  const nextPath = sanitizeLocalPath(typeof query.next === "string" ? query.next : "/");
  return <LoginForm nextPath={nextPath} />;
}
