'use client';
import { useEffect, useState } from 'react';
import { pulaRotasLocais } from '../lib/fonte-painel';
import { mostrarAssistente, rotaAssistente } from '../lib/primeiro-uso';

// Assistente de primeira vez VISIVEL na tela principal: le o GET
// /config/primeiro-uso/status do painel local (montado sem chave
// escondida) e, enquanto a configuracao nao foi concluida, mostra a
// entrada do assistente com texto e link para /config - nao depende
// de engrenagem nem de tooltip. Concluido ou sem backend local
// (relay/Vercel), nao renderiza nada. Modo padrao DEMO; nenhuma
// troca para REAL nasce aqui.
export default function PrimeiroUsoAviso() {
  const [status, setStatus] = useState<unknown>(null);
  useEffect(() => {
    if (pulaRotasLocais(process.env.NEXT_PUBLIC_PAINEL_FONTE)) return;
    let vivo = true;
    fetch('/config/primeiro-uso/status', { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => { if (vivo) setStatus(j); })
      .catch(() => { if (vivo) setStatus(null); });
    return () => { vivo = false; };
  }, []);
  if (!mostrarAssistente(status)) return null;
  return <div role="status" data-testid="primeiro-uso-aviso"
    aria-label="Assistente de primeira vez"
    style={{ position: 'fixed', left: 8, bottom: 4, zIndex: 60,
      maxWidth: 340, padding: '8px 10px', fontSize: 12, lineHeight: 1.45,
      borderRadius: 10, border: '1px solid rgba(168,85,247,.55)',
      background: 'linear-gradient(135deg,rgba(255,255,255,.14),rgba(255,255,255,.03) 55%),rgba(8,10,28,.72)',
      WebkitBackdropFilter: 'blur(14px)', backdropFilter: 'blur(14px)',
      color: '#e7e9ff' }}>
    <b>Primeira vez no Omni?</b>{' '}
    <span>Configure suas conexões no assistente. Modo padrão: DEMO.</span>{' '}
    <a href={rotaAssistente(status)}
      style={{ color: '#c4b5fd', fontWeight: 700, textDecoration: 'underline' }}>
      Abrir assistente de configuração
    </a>
  </div>;
}
