// v22x4 commit 10 (decisão registrada): o painel exige login do dono.
// Server Component: valida a sessão Supabase no cookie httpOnly e
// redireciona para /login; sem sessão NENHUM dado do painel renderiza.
// v22x36b: no build de EXPORT estatico (PAINEL_EXPORT=1, app local do
// PC servido pela FastAPI) nao ha servidor Next nem cookie de sessao -
// a pagina pre-renderiza SEM o gate (o acesso local ja e do dono, como
// antes do v22x36). Na Vercel (standalone) o gate segue intacto: o
// cookies() marca a rota como dinamica em runtime.
import { cookies } from 'next/headers';
import { redirect } from 'next/navigation';
import { getOwnerSessionFromCookies } from '../lib/panel-auth';
import HomeClient from './home-client';

export default async function Page() {
  if (process.env.PAINEL_EXPORT !== '1') {
    const session = await getOwnerSessionFromCookies(await cookies());
    if (!session) redirect('/login');
  }
  return <HomeClient />;
}
