'use client';
// v22x35.1 (decisão registrada): card Deriv REAL da Configuracao
// Inicial do app local. Token DEMO mascarado -> POST /config/token-demo
// (servidor local grava DIRETO no Credential Manager do Windows; nunca
// em arquivo/log). Conta nao-DEMO = recusada com aviso. "Trocar o
// token depois" reabre o campo sobre o estado Funcionando.
import { useEffect, useState } from 'react';

type Fase = 'carregando' | 'pronto' | 'funcionando';

export default function DerivCard() {
  const [fase, setFase] = useState<Fase>('carregando');
  const [token, setToken] = useState('');
  const [trocando, setTrocando] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [status, setStatus] = useState('● Não conectado');
  const [ok, setOk] = useState(false);

  useEffect(() => {
    let vivo = true;
    fetch('/config/token-demo/status', { cache: 'no-store' })
      // bug 11: rota ausente (404 JSON) nao e token ausente; sem
      // r.ok o card dizia "Nao conectado" com o relay DEMO vivo.
      .then((r) => { if (!r.ok) throw new Error('status'); return r.json(); })
      .then((j) => {
        if (!vivo) return;
        if (j && j.tem_token) {
          setFase('funcionando');
          setStatus('● Funcionando');
          setOk(true);
        } else {
          setFase('pronto');
        }
      })
      .catch(() => { if (vivo) { setFase('pronto'); setStatus('○ Status indisponível'); } });
    return () => { vivo = false; };
  }, []);

  async function chamar(caminho: string) {
    setOcupado(true);
    try {
      const r = await fetch(caminho, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token }),
      });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j.ok) {
        if (caminho.endsWith('/testar')) {
          setStatus('● DEMO confirmada: ' + (j.loginid || '') + (j.moeda ? ' (' + j.moeda + ')' : ''));
          setOk(true);
        } else {
          setFase('funcionando');
          setTrocando(false);
          setToken('');
          setStatus('● Funcionando');
          setOk(true);
        }
      } else if (j.motivo === 'conta_nao_demo' || r.status === 422) {
        setStatus('✕ Conta não é DEMO, recusada. Use token de conta virtual.');
        setOk(false);
      } else {
        setStatus('✕ ' + (j.detail || 'Falha na conexão'));
        setOk(false);
      }
    } catch {
      setStatus('✕ Servidor local indisponível');
      setOk(false);
    } finally {
      setOcupado(false);
    }
  }

  const campoAberto = fase === 'pronto' || trocando;
  return (
    <div className="v7-conn-card">
      <span className="v7-ci" style={{ background: 'rgba(255,68,79,.15)', color: '#ff444f' }}>D</span>
      <div><h3>Deriv</h3><p>Login/autorização, só conta demo. Conta real bloqueada.</p></div>
      <div className="v7-cc-act">
        {campoAberto && (
          <>
            <input
              className="v7-cfg-input"
              type="password"
              autoComplete="off"
              placeholder="Token Deriv DEMO..."
              aria-label="Token Deriv DEMO"
              value={token}
              onChange={(e) => setToken(e.target.value)}
            />
            <button type="button" className="v7-conn-btn" disabled={ocupado || token.length < 8}
              onClick={() => chamar('/config/token-demo/testar')}>
              {ocupado ? 'Testando...' : 'Testar Conexão'}
            </button>
            <button type="button" className="v7-conn-btn" disabled={ocupado || token.length < 8}
              onClick={() => chamar('/config/token-demo')}>
              {ocupado ? 'Conectando...' : 'Conectar →'}
            </button>
          </>
        )}
        {fase === 'funcionando' && !trocando && (
          <button type="button" className="v7-conn-btn" disabled={ocupado}
            onClick={() => { setTrocando(true); setStatus('○ Informe o novo token'); setOk(false); }}>
            Trocar token
          </button>
        )}
        <span className={'v7-conn-status' + (ok ? '' : ' off')}>{status}</span>
      </div>
    </div>
  );
}
