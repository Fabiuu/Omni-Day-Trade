'use client';
import { useEffect, useState } from 'react';
import { pulaRotasLocais } from '../lib/fonte-painel';

// w75: linha discreta de Acesso ao host (watchdog de rede do PC), acima da
// linha de backup. Le /api/saude (so leitura). Sem a rota ou com erro, nao
// renderiza nada. Alerta so muda a cor (ambar).
type Saude = { acesso_host?: { estado?: string; via?: string; quedas?: number } };
const POLL_SAUDE_MS = 2 * 60 * 1000;

export default function SaudeAviso() {
  const [saude, setSaude] = useState<Saude | null>(null);
  useEffect(() => {
    // bug 8: rota so do PC local; com fonte relay nao faz polling 404.
    if (pulaRotasLocais(process.env.NEXT_PUBLIC_PAINEL_FONTE)) return;
    let vivo = true;
    const ler = async () => {
      try {
        const r = await fetch('/api/saude', { cache: 'no-store' });
        const j = r.ok ? await r.json() : null;
        if (vivo) setSaude(j);
      } catch { if (vivo) setSaude(null); }
    };
    ler();
    const id = setInterval(ler, POLL_SAUDE_MS);
    return () => { vivo = false; clearInterval(id); };
  }, []);
  const ar = saude?.acesso_host;
  const est = typeof ar?.estado === 'string' ? ar.estado : null;
  if (est === null) return null;
  const ok = est === 'OK';
  const texto = 'Acesso ao host: ' + (ok ? 'ok' + (ar?.via ? ' (' + ar.via + ')' : '')
    : est === 'ATENCAO' ? 'instavel' : 'sem leitura')
    + (typeof ar?.quedas === 'number' && ar.quedas > 0 ? ' · quedas ' + ar.quedas : '');
  return <div role="status" data-testid="acesso-host" data-alerta={ok ? '0' : '1'}
    style={{ position: 'fixed', right: 8, bottom: 20, zIndex: 60, pointerEvents: 'none',
      padding: '1px 8px', fontSize: 10, lineHeight: 1.4, borderRadius: 8,
      border: ok ? '1px solid rgba(255,255,255,.22)' : '1px solid rgba(251,191,36,.55)',
      background: ok ? 'rgba(8,10,28,.35)' : 'rgba(180,83,9,.30)',
      color: ok ? '#a7aac5' : '#fbbf24' }}>{texto}</div>;
}
