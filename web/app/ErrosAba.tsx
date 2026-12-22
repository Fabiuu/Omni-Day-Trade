'use client';
// assistente 30/11: aba "Erros" do painel. Lista erros agrupados (modulo, codigo,
// contagem, solucao) a partir de /api/forex/relay/erros (odt_erros, escrito
// pelo relay do motor). Sem a rota ou com falha: aviso honesto.
import { useEffect, useState } from 'react';
import { agrupaErros, classificaErros, AVISO_VAZIO_NAO_CONFIRMADO, EstadoErros, ErroAgrupado } from '../lib/erros-painel';

export default function ErrosAba() {
  const [teste,setTeste]=useState('');
  const [testando,setTestando]=useState(false);
  async function testarLog(){
    if (testando) return;
    setTestando(true);
    try {
      const r=await fetch('/api/forex/relay/log-test',{method:'POST'});
      if (!r.ok) throw new Error('unavailable');
      const j=await r.json();
      setTeste(j.persisted?'Teste persistido no Supabase. Nenhum comando ao PC.':'Persistencia nao confirmada. Confira Supabase/env.');
    } catch {
      setTeste('Falha ao testar a persistencia do log. Nenhum comando ao PC.');
    } finally {
      setTestando(false);
    }
  }
  const [aberto, setAberto] = useState(false);
  const [lista, setLista] = useState<ErroAgrupado[] | null>(null);
  const [parcial,setParcial]=useState(false);
  const [estado, setEstado] = useState<EstadoErros>('indisponivel');
  useEffect(() => {
    if (!aberto) return;
    let morto = false;
    let t: ReturnType<typeof setInterval> | null = null;
    async function carrega() {
      try {
        const r = await fetch('/api/forex/relay/erros?limit=200', { cache: 'no-store' });
        // bug 8: 404 = rota inexistente neste painel; para o polling.
        if (r.status === 404) { if (t) clearInterval(t); if (!morto) { setEstado('indisponivel'); setLista(null); } return; }
        if (!r.ok) throw new Error('unavailable');
        const rows = await r.json();setParcial(r.headers.get('X-Erros-Modo')==='local-parcial');
        const est = classificaErros(true, r.headers.get('X-Erros-Modo'), rows);
        if (!morto) { setEstado(est); setLista(est === 'indisponivel' ? null : agrupaErros(rows)); }
      } catch {
        if (!morto) { setEstado('indisponivel'); setLista(null); }
      }
    }
    carrega();
    t = setInterval(carrega, 30000);
    return () => { morto = true; if (t) clearInterval(t); };
  }, [aberto]);
  return (
    <div className="v7-erros-aba">
      <button type="button" onClick={() => setAberto(!aberto)}>
        {aberto ? 'Fechar Erros' : 'Erros'}
      </button>
      {aberto && <div className="v7-erros-painel v7-glass"><button type="button" onClick={testarLog} disabled={testando}>{testando?'Testando...':'Testar persistencia do log (sem comando)'}</button>{teste&&<p role="status">{teste}</p>}{parcial&&<p>Somente diagnosticos temporarios desta instancia web; historico Supabase indisponivel.</p>}{(lista === null
        ? <span className="warn">fonte de erros indisponivel neste painel</span>
        : lista.length === 0
          ? (estado === 'vazio_nao_confirmado'
            ? <span className="warn">{AVISO_VAZIO_NAO_CONFIRMADO}</span>
            : <span className="ok">sem erros recentes</span>)
          : <table><thead><tr><th>Hora</th><th>Modulo</th><th>Codigo</th><th>Qtd</th><th>Mensagem</th><th>Solucao</th></tr></thead>
            <tbody>{lista.map((e) => (
              <tr key={e.modulo + e.codigo}>
                <td>{e.ultimo_ts === null ? '-' : new Date(e.ultimo_ts * 1000).toLocaleString('pt-BR')}</td>
                <td>{e.modulo}</td><td>{e.codigo}</td><td>{e.contagem}</td>
                <td>{e.mensagem.slice(0, 140)}</td><td>{e.solucao}</td>
              </tr>))}</tbody></table>)}</div>}
    </div>
  );
}
