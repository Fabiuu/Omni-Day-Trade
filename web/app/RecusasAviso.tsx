'use client';
import { useEffect, useState } from 'react';
import { pulaRotasLocais } from '../lib/fonte-painel';

// Recusas DEMO (por que o robo nao entrou). Le /api/recusas (so leitura).
// Sem a rota, com erro ou sem recusas, nao renderiza nada.
type Recusas = { total?: number; motivos?: Record<string, number> };
const POLL_RECUSAS_MS = 60 * 1000;

export default function RecusasAviso() {
  const [rec, setRec] = useState<Recusas | null>(null);
  useEffect(() => {
    // bug 8: rota so do PC local; com fonte relay nao faz polling 404.
    if (pulaRotasLocais(process.env.NEXT_PUBLIC_PAINEL_FONTE)) return;
    let vivo = true;
    const ler = async () => {
      try {
        const r = await fetch('/api/recusas', { cache: 'no-store' });
        const j = r.ok ? await r.json() : null;
        if (vivo) setRec(j);
      } catch { if (vivo) setRec(null); }
    };
    ler();
    const id = setInterval(ler, POLL_RECUSAS_MS);
    return () => { vivo = false; clearInterval(id); };
  }, []);
  const motivos = rec?.motivos ?? {};
  const top = Object.entries(motivos).sort((a, b) => b[1] - a[1]).slice(0, 5);
  if (!rec || typeof rec.total !== 'number' || rec.total === 0) return null;
  return <div role="status" data-testid="recusas-demo"
    style={{ position: 'fixed', right: 8, bottom: 40, zIndex: 60, pointerEvents: 'none',
      padding: '1px 8px', fontSize: 10, lineHeight: 1.4, borderRadius: 8,
      border: '1px solid rgba(255,255,255,.22)', background: 'rgba(8,10,28,.35)',
      color: '#a7aac5' }}>Recusas: {rec.total} · {top.map(([k, v]) => k + ' ' + v).join(' · ')}</div>;
}
