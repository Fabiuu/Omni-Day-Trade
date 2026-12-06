'use client';
import { useEffect, useState } from 'react';
import { pulaRotasLocais } from '../lib/fonte-painel';

// v22x37u/x: linha discreta de backup, sempre visivel, estilo glass v7.
// Le /api/backup/status (PC local). Posicao FIXA no canto (nao entra no
// fluxo, nao muda o layout nem a animacao). Falha/atraso ficam ambar.
// Sem a rota (Vercel) ou com erro de leitura, nao renderiza nada.
type EstadoBackup = { estado?: string; alerta?: boolean; ultimo_ok_ts?: number | null; drive?: string };
const POLL_BACKUP_MS = 5 * 60 * 1000;

function haQuanto(ts: number | null | undefined): string {
  if (typeof ts !== 'number') return '';
  const h = Math.max(0, Math.floor((Date.now() / 1000 - ts) / 3600));
  return h < 1 ? 'menos de 1h' : h + 'h';
}

export default function BackupAviso() {
  const [estado, setEstado] = useState<EstadoBackup | null>(null);
  useEffect(() => {
    // Decisão registrada (06/12, Quest): com NEXT_PUBLIC_PAINEL_FONTE=relay
    // o painel NÃO chama /api/backup/status (404 esperado na Vercel — a
    // rota nem existe no repo); backup no relay fica pra depois do instalador.
    if (pulaRotasLocais(process.env.NEXT_PUBLIC_PAINEL_FONTE)) return;
    let vivo = true;
    const ler = async () => {
      try {
        const r = await fetch('/api/backup/status', { cache: 'no-store' });
        const j = r.ok ? await r.json() : null;
        if (vivo) setEstado(j);
      } catch { if (vivo) setEstado(null); }
    };
    ler();
    const id = setInterval(ler, POLL_BACKUP_MS);
    return () => { vivo = false; clearInterval(id); };
  }, []);
  if (!estado || typeof estado.estado !== 'string') return null;
  const alerta = estado.alerta === true;
  const texto = estado.estado === 'atrasado'
    ? 'Backup atrasado: mais de 36 h sem backup'
    : estado.estado === 'falhou'
      ? 'Ultimo backup falhou'
      : estado.estado === 'ok'
        ? 'Backup ok ha ' + haQuanto(estado.ultimo_ok_ts)
        : 'Backup: aguardando o primeiro';
  const drive = estado.drive === 'conectado' ? '' : ' | Drive nao conectado';
  return <div role="status" data-testid="backup-aviso" data-alerta={alerta ? '1' : '0'}
    style={{ position: 'fixed', right: 8, bottom: 4, zIndex: 60, pointerEvents: 'none',
      padding: '1px 8px', fontSize: 10, lineHeight: 1.4, borderRadius: 8,
      border: alerta ? '1px solid rgba(251,191,36,.55)' : '1px solid rgba(255,255,255,.22)',
      background: alerta ? 'rgba(180,83,9,.30)' : 'linear-gradient(135deg,rgba(255,255,255,.14),rgba(255,255,255,.03) 55%),rgba(8,10,28,.35)',
      WebkitBackdropFilter: 'blur(14px)', backdropFilter: 'blur(14px)',
      color: alerta ? '#fbbf24' : '#a7aac5' }}>{texto + drive}</div>;
}
