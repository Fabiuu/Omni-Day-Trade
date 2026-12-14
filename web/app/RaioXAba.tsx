'use client';
// Item 22: pagina raio-x do painel. Le somente /api/forex/relay/trades e
// /api/forex/relay/status (contrato publico). Refresh no maximo a cada 30s,
// so com a aba aberta. Sem dado: vazio/erro honesto, nunca inventa.
import { useEffect, useState } from 'react';
import { classificaRaioX, resumeOperacoes, EstadoRaioX, OperacaoRaioX } from '../lib/raiox-painel';

export default function RaioXAba() {
  const [aberto, setAberto] = useState(false);
  const [estado, setEstado] = useState<EstadoRaioX>('erro');
  const [lista, setLista] = useState<OperacaoRaioX[]>([]);
  useEffect(() => {
    if (!aberto) return;
    let morto = false;
    async function carrega() {
      try {
        const [rt, rs] = await Promise.all([
          fetch('/api/forex/relay/trades?limit=50', { cache: 'no-store' }),
          fetch('/api/forex/relay/status', { cache: 'no-store' }),
        ]);
        if (!rt.ok || !rs.ok) throw new Error('unavailable');
        const rows = await rt.json();
        await rs.json().catch(() => null);
        if (!morto) {
          setEstado(classificaRaioX(true, rows));
          setLista(resumeOperacoes(rows));
        }
      } catch {
        if (!morto) { setEstado('erro'); setLista([]); }
      }
    }
    carrega();
    const t = setInterval(carrega, 30000);
    return () => { morto = true; clearInterval(t); };
  }, [aberto]);
  return (
    <div className="v7-erros-aba">
      <button type="button" onClick={() => setAberto(!aberto)}>
        {aberto ? 'Fechar Raio-X' : 'Raio-X'}
      </button>
      {aberto && <div className="v7-erros-painel v7-glass">
        {estado === 'erro'
          ? <span className="warn">fonte do raio-x indisponivel neste painel</span>
          : estado === 'vazio'
            ? <span className="ok">sem operacoes recentes</span>
            : <table><thead><tr><th>Hora</th><th>Par</th><th>Direcao</th><th>Resultado</th></tr></thead>
              <tbody>{lista.map((o, i) => (
                <tr key={i}><td>{o.hora}</td><td>{o.par}</td><td>{o.direcao}</td><td>{o.resultado}</td></tr>
              ))}</tbody></table>}
      </div>}
    </div>
  );
}
