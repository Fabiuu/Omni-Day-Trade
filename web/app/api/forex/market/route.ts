import { NextRequest, NextResponse } from 'next/server';
import { requireOwner } from '../../../../lib/panel-auth';
import { marketSnapshot } from '../../../../lib/market-snapshot';
export const runtime='nodejs';
export const dynamic='force-dynamic';
export const maxDuration=45;
export async function GET(request:NextRequest) {
  const deny=await requireOwner(request);if(deny)return deny;
  return NextResponse.json({items:await marketSnapshot()}, {headers:{'Cache-Control':'private, max-age=300'}});
}
