import { notFound } from 'next/navigation';
import PreviewLog from './PreviewLog';
import MarketCards from '../MarketCards';
// Next 15: config de segmento exige literal estatico — condicional com
// process.env nao e aceita (erro de build). force-static em todos os
// modos: o gate (VERCEL_ENV) e avaliado no build e a Vercel builda por
// deployment, entao preview renderiza e producao/export dao 404 igual
// a antes; os dados vivos vem dos client components via API.
export const dynamic='force-static';
export default function Preview(){if(process.env.VERCEL_ENV!=='preview')notFound();return <main className="market-preview" style={{maxWidth:950,margin:'40px auto',padding:20}}><h1>Fontes reais do painel · PREVIEW</h1><p>Somente leitura de fontes publicas. Sem conta do motor, Supabase de producao ou comandos. Dados da corretora OTC, nao indices oficiais spot. Horarios no fuso do navegador.</p><section style={{display:'grid',gap:24,gridTemplateColumns:'repeat(auto-fit,minmax(280px,1fr))'}}><MarketCards endpoint="/api/mercado-preview"/></section><PreviewLog/></main>}
