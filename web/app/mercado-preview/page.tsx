import { notFound } from 'next/navigation';
import PreviewLog from './PreviewLog';
import MarketCards from '../MarketCards';
// update1 (decisão registrada, rotina): output:export nao aceita force-dynamic
// (quebrava o build estatico inteiro do painel local). No build de export
// a pagina vira estatica (ela ja devolve notFound() fora de preview); na
// Vercel segue force-dynamic byte-identica.
export const dynamic=process.env.PAINEL_EXPORT==='1'?'force-static':'force-dynamic';
export default function Preview(){if(process.env.VERCEL_ENV!=='preview')notFound();return <main className="market-preview" style={{maxWidth:950,margin:'40px auto',padding:20}}><h1>Fontes reais do painel · PREVIEW</h1><p>Somente leitura de fontes publicas. Sem conta do motor, Supabase de producao ou comandos. Dados da corretora OTC, nao indices oficiais spot. Horarios no fuso do navegador.</p><section style={{display:'grid',gap:24,gridTemplateColumns:'repeat(auto-fit,minmax(280px,1fr))'}}><MarketCards endpoint="/api/mercado-preview"/></section><PreviewLog/></main>}
