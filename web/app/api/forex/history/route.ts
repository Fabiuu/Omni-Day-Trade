import { NextRequest, NextResponse } from 'next/server';
import { requireOwner } from '../../../../lib/panel-auth';
export const dynamic = 'force-dynamic';
export async function GET(request: NextRequest) {
  const deny = await requireOwner(request);
  if (deny) return deny;
  const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),3000);
  try {
    const base=process.env.OMNIDAYT_API_URL||'http://127.0.0.1:8000';
    const response=await fetch(`${base}/forex/history`,{cache:'no-store',signal:controller.signal});
    if(!response.ok)throw new Error('unavailable');
    return NextResponse.json(await response.json(),{headers:{'Cache-Control':'no-store'}});
  }catch{return NextResponse.json({detail:'Histórico Forex indisponível'},{status:503});}
  finally{clearTimeout(timer);}
}
