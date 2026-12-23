import { createAdminLoginHandler, PasswordMisconfiguredError } from "@kor-travel/ui/admin-auth";
import { createAdminLoginLimit } from "@kor-travel/ui/admin-login-limit";

import {
  SESSION_AUDIENCE,
  adminAuth,
  adminPasswordConfigured,
  adminPasswordRotation,
  sanitizeLocalPath,
} from "@/lib/auth";

export const runtime = "nodejs";

export const POST = createAdminLoginHandler({
  ...adminAuth,
  sanitizeNext: sanitizeLocalPath,
  // 화면 서버가 하나라 프로세스 메모리에서 센다.
  limit: createAdminLoginLimit({ key: SESSION_AUDIENCE }),
  verifyPassword: async (password) => {
    if (!adminPasswordConfigured()) throw new PasswordMisconfiguredError();
    return adminPasswordRotation().verify(password);
  },
});
