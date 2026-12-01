import { panelErrors } from '../../../lib/panel-errors-server';
import { NextRequest, NextResponse } from 'next/server';
import { marketSnapshot } from '../../../lib/market-snapshot';
export const dynamic='force-dynamic';export const runtime='nodejs';export const maxDuration=45;
export async function GET(request:NextRequest){if(process.env.VERCEL_ENV!=='preview')return NextResponse.json({detail:'Not found'},{status:404});if(request.nextUrl.searchParams.has('errors'))return NextResponse.json({errors:panelErrors()},{headers:{'Cache-Control':'no-store'}});return NextResponse.json({items:await marketSnapshot()},{headers:{'Cache-Control':'private, max-age=300'}})}
