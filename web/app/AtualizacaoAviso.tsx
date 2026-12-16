'use client';
import { useEffect, useState } from 'react';
import { pulaRotasLocais } from '../lib/fonte-painel';
import { atualizacaoDisponivel } from '../lib/atualizacao';

// Atualizacao 1 clique VISIVEL na tela principal: le o GET
// /config/atualizacao/status do painel local e, havendo versao nova,
// mostra o botao Atualizar agora. Um clique = um POST
// /config/atualizacao/instalar {confirmar: true} (sem etapa extra);
// quem baixa e verifica (sha256) e o updater existente, disparado
// pelo servidor local gated. Sem atualizacao ou sem backend local
// (relay/Vercel), nao renderiza nada. Nenhuma troca de modo nasce
// aqui: atualizar nunca muda DEMO/REAL.
export default function AtualizacaoAviso() {
  const [status, setStatus] = useState<unknown>(null);
  const [fase, setFase] = useState<'pronto' | 'enviando' | 'iniciada' | 'erro'>('pronto');
  useEffect(() => {
    if (pulaRotasLocais(process.env.NEXT_PUBLIC_PAINEL_FONTE)) return;
    let vivo = true;
    fetch('/config/atualizacao/status', { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => { if (vivo) setStatus(j); })
      .catch(() => { if (vivo) setStatus(null); });
    return () => { vivo = false; };
  }, []);
  const info = atualizacaoDisponivel(status);
  if (!info) return null;
  const atualizar = () => {
    if (fase === 'enviando' || fase === 'iniciada') return;
    setFase('enviando');
    fetch('/config/atualizacao/instalar', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ confirmar: true }),
    })
      .then((r) => setFase(r.ok ? 'iniciada' : 'erro'))
      .catch(() => setFase('erro'));
  };
  return <div role="status" data-testid="atualizacao-aviso"
    aria-label="Atualização disponível"
    style={{ position: 'fixed', right: 8, bottom: 4, zIndex: 60,
      maxWidth: 340, padding: '8px 10px', fontSize: 12, lineHeight: 1.45,
      borderRadius: 10, border: '1px solid rgba(96,165,250,.55)',
      background: 'linear-gradient(135deg,rgba(255,255,255,.14),rgba(255,255,255,.03) 55%),rgba(8,10,28,.72)',
      WebkitBackdropFilter: 'blur(14px)', backdropFilter: 'blur(14px)',
      color: '#e7e9ff' }}>
    <b>Atualização disponível</b>{' '}
    <span>{`v${info.atual} → v${info.versao}.`}</span>{' '}
    {fase === 'iniciada'
      ? <span>Atualização iniciada. O Omni vai reiniciar sozinho.</span>
      : info.podeAtualizar
        ? <button type="button" onClick={atualizar}
            disabled={fase === 'enviando'}
            style={{ color: '#93c5fd', fontWeight: 700, background: 'none',
              border: 'none', padding: 0, cursor: 'pointer',
              textDecoration: 'underline', fontSize: 12 }}>
            {fase === 'enviando' ? 'Atualizando…' : 'Atualizar agora'}
          </button>
        : <span>Use o menu da bandeja para atualizar.</span>}
    {fase === 'erro' && <span>{' '}Não foi possível iniciar a atualização.</span>}
  </div>;
}
