import { createAdminAccountsHandler } from "@kor-travel/ui/admin-accounts";

import { adminAccounts, adminAuth, loginLimit } from "@/lib/auth";

export const runtime = "nodejs";

const handle = createAdminAccountsHandler({ ...adminAuth, accounts: () => adminAccounts(), limit: loginLimit });

export { handle as GET, handle as POST };
