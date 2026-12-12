import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';

/**
 * WEB-009: this is a dead stub — web/src/middleware.ts is the live edge hook
 * on Next 15. Header dumping here would log `cookie` and `authorization` if
 * the file were ever auto-loaded (Next 16 treats proxy.ts as the convention),
 * so no request metadata is logged at all.
 */
export function proxy(_request: NextRequest) {
  return NextResponse.next();
}

export const config = {
  matcher: '/:path*',
};