'use client';
// v22x36b-config (decisão registrada): campos FUNCIONAIS da Configuracao
// Inicial. Segredos (senha de recuperacao, chaves) vao DIRETO para o
// Credential Manager do Windows via /config/segredos/* (nunca em
// arquivo/log/tela). Preferencias (pasta/retencao/alertas/termos) vao
// para o config local via /config/preferencias. Finalizar marca a
// configuracao como concluida (o app roda com o que esta no cofre).
import { useEffect, useState } from 'react';

type EstadoSegredo = 'carregando' | 'vazio' | 'gravado';

function SegredoCard(props: { nome: string; titulo: string; descricao: string; placeholder: string; icone: React.ReactNode; }) {
  const [estado, setEstado] = useState<EstadoSegredo>('carregando');
  const [valor, setValor] = useState('');
  const [editando, setEditando] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [msg, setMsg] = useState('');

  useEffect(() => {
    let vivo = true;
    fetch('/config/segredos/status-completo', { cache: 'no-store' })
      .then((r) => r.json())
      .then((j) => {
        if (!vivo) return;
        const chave = props.nome.replace(/-/g, '_');
        setEstado(j && j[chave] ? 'gravado' : 'vazio');
      })
      .catch(() => { if (vivo) setEstado('vazio'); });
    return () => { vivo = false; };
  }, [props.nome]);

  async function salvar() {
    setOcupado(true); setMsg('');
    try {
      const r = await fetch('/config/segredos/' + props.nome, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ segredo: valor }),
      });
      if (r.ok) {
        setEstado('gravado'); setEditando(false); setValor('');
        setMsg('● Gravado no cofre do Windows');
      } else {
        setMsg('✕ Valor recusado (verifique o tamanho/formato)');
      }
    } catch { setMsg('✕ Falha ao gravar'); }
    setOcupado(false);
  }

  async function apagar() {
    setOcupado(true); setMsg('');
    try {
      await fetch('/config/segredos/' + props.nome, { method: 'DELETE' });
      setEstado('vazio'); setEditando(true); setMsg('');
    } catch { setMsg('✕ Falha ao apagar'); }
    setOcupado(false);
  }

  return (
    <div className="v7-conn-card">
      <span className="v7-ci">{props.icone}</span>
      <div><h3>{props.titulo}</h3><p>{props.descricao}</p></div>
      <div className="v7-cc-act">
        {estado === 'gravado' && !editando
          ? <>
              <span className="v7-conn-status ok">● Configurado</span>
              <button type="button" className="v7-conn-btn" disabled={ocupado} onClick={() => setEditando(true)}>Trocar</button>
              <button type="button" className="v7-conn-btn" disabled={ocupado} onClick={apagar}>Apagar</button>
            </>
          : <>
              <input className="v7-cfg-input" type="password" placeholder={props.placeholder}
                value={valor} onChange={(e) => setValor(e.target.value)} />
              <button type="button" className="v7-conn-btn" disabled={ocupado || valor.trim().length < 8} onClick={salvar}>
                {ocupado ? 'Gravando…' : 'Salvar'}
              </button>
            </>}
        {msg && <span className="v7-conn-status">{msg}</span>}
      </div>
    </div>
  );
}

export function NvidiaCard() {
  return <SegredoCard nome="nvidia-key" titulo="Chave Principal dos Agentes"
    descricao="NVIDIA (Nemotron), a mais forte. Gratuita em build.nvidia.com." placeholder="Cole a chave da NVIDIA..."
    icone={<span style={{ color: '#76b900', fontWeight: 700 }}>N</span>} />;
}

// update1 (decisão registrada): reservas gratuitas de IA - o motor reveza
// automaticamente quando uma chave esgota a cota do dia. Todas
// opcionais; quanto mais chaves, mais tempo de IA por dia.
export function LlmReservasSection() {
  return <>
    <div className="v7-cfg-sub"><h3>Reservas de IA (opcional)</h3><p>Chaves gratuitas que entram no revezamento quando a principal esgota a cota do dia.</p></div>
    <div className="v7-conn-grid">
      <SegredoCard nome="llm-groq" titulo="Groq" descricao="Gratuita em console.groq.com. Modelos gpt-oss." placeholder="Cole a chave da Groq..." icone={<span style={{ color: '#f55036', fontWeight: 700 }}>G</span>} />
      <SegredoCard nome="llm-gemini" titulo="Gemini 1" descricao="Gratuita em aistudio.google.com. Flash Lite." placeholder="Cole a chave do Gemini..." icone={<span style={{ color: '#4285f4', fontWeight: 700 }}>G</span>} />
      <SegredoCard nome="llm-gemini2" titulo="Gemini 2" descricao="Segunda chave Gemini (outra conta), dobra a cota." placeholder="Cole a segunda chave..." icone={<span style={{ color: '#4285f4', fontWeight: 700 }}>G2</span>} />
      <SegredoCard nome="llm-openrouter" titulo="OpenRouter" descricao="Gratuita em openrouter.ai. Nemotron free." placeholder="Cole a chave do OpenRouter..." icone={<span style={{ color: '#a855f7', fontWeight: 700 }}>O</span>} />
    </div>
  </>;
}

// update1 (decisão registrada): relay remoto - necessario para ver o painel e
// receber o estado do motor pelo celular (Vercel). 3 valores gravados no
// cofre (os mesmos que o relay le).
export function RelayCard() {
  const [url, setUrl] = useState('');
  const [chave, setChave] = useState('');
  const [hmac, setHmac] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const [msg, setMsg] = useState('');
  const [gravados, setGravados] = useState(0);
  useEffect(() => {
    let vivo = true;
    fetch('/config/segredos/status-completo', { cache: 'no-store' })
      .then((r) => r.json())
      .then((j) => { if (vivo && j) setGravados(['relay_url', 'relay_key', 'relay_hmac'].filter((k) => j[k]).length); })
      .catch(() => {});
    return () => { vivo = false; };
  }, []);
  async function salvar() {
    setOcupado(true); setMsg('');
    const itens: Array<[string, string]> = [['relay-url', url], ['relay-key', chave], ['relay-hmac', hmac]];
    try {
      for (const [nome, valor] of itens) {
        if (!valor.trim()) continue;
        const r = await fetch('/config/segredos/' + nome, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ segredo: valor.trim() }) });
        if (!r.ok) { setMsg('✕ Valor recusado em ' + nome); setOcupado(false); return; }
      }
      setMsg('● Gravado no cofre do Windows'); setUrl(''); setChave(''); setHmac('');
      setGravados((g) => Math.max(g, itens.filter(([, v]) => v.trim()).length));
    } catch { setMsg('✕ Falha ao gravar'); }
    setOcupado(false);
  }
  return <>
    <div className="v7-cfg-sub"><h3>Painel remoto (opcional)</h3><p>Para ver o painel pelo celular: endereço e chaves do seu projeto Supabase (plano gratuito).</p></div>
    <div className="v7-conn-card">
      <span className="v7-ci"><span style={{ color: '#3ecf8e', fontWeight: 700 }}>S</span></span>
      <div><h3>Supabase (relay)</h3><p>{gravados > 0 ? '● ' + gravados + '/3 gravados' : 'Project URL, anon key e segredo HMAC'}</p></div>
      <div className="v7-cc-act" style={{ flexDirection: 'column', alignItems: 'stretch', gap: 6 }}>
        <input className="v7-cfg-input" type="text" placeholder="Project URL (https://....supabase.co)" value={url} onChange={(e) => setUrl(e.target.value)} />
        <input className="v7-cfg-input" type="password" placeholder="Chave do relay..." value={chave} onChange={(e) => setChave(e.target.value)} />
        <input className="v7-cfg-input" type="password" placeholder="Segredo HMAC do relay..." value={hmac} onChange={(e) => setHmac(e.target.value)} />
        <button type="button" className="v7-conn-btn" disabled={ocupado || (!url.trim() && !chave.trim() && !hmac.trim())} onClick={salvar}>{ocupado ? 'Gravando…' : 'Salvar'}</button>
        {msg && <span className="v7-conn-status">{msg}</span>}
      </div>
    </div>
  </>;
}

// update1 (decisão registrada, opcao c): alerta de robo parado - local imediato
// (bandeja + balao + painel) e, SE quiser, WhatsApp via CallMeBot
// (gratuito, chave por usuario). O telefone fica nas preferencias locais.
export function CallMeBotCard() {
  const [fone, setFone] = useState('');
  const [chave, setChave] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const [msg, setMsg] = useState('');
  useEffect(() => {
    let vivo = true;
    fetch('/config/preferencias', { cache: 'no-store' }).then((r) => r.json())
      .then((j) => { if (vivo && j && j.callmebot_phone) setFone(j.callmebot_phone); }).catch(() => {});
    return () => { vivo = false; };
  }, []);
  async function salvar() {
    setOcupado(true); setMsg('');
    try {
      if (fone.trim()) {
        await fetch('/config/preferencias', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ callmebot_phone: fone.trim() }) });
      }
      if (chave.trim()) {
        const r = await fetch('/config/segredos/callmebot-key', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ segredo: chave.trim() }) });
        if (!r.ok) { setMsg('✕ Chave recusada'); setOcupado(false); return; }
      }
      setMsg('● Gravado'); setChave('');
    } catch { setMsg('✕ Falha ao gravar'); }
    setOcupado(false);
  }
  return <>
    <div className="v7-cfg-sub"><h3>Alerta de robô parado</h3><p>O alerta local (bandeja + balão + painel) é sempre ativo. Para receber também no WhatsApp, crie sua chave gratuita no CallMeBot e cole aqui.</p></div>
    <div className="v7-conn-card">
      <span className="v7-ci"><span style={{ color: '#25d366', fontWeight: 700 }}>W</span></span>
      <div><h3>WhatsApp (CallMeBot)</h3><p>Opcional. Telefone com DDI e a chave do CallMeBot.</p></div>
      <div className="v7-cc-act" style={{ flexDirection: 'column', alignItems: 'stretch', gap: 6 }}>
        <input className="v7-cfg-input" type="text" placeholder="Telefone, ex.: +15557654321" value={fone} onChange={(e) => setFone(e.target.value)} />
        <input className="v7-cfg-input" type="password" placeholder="Chave do CallMeBot..." value={chave} onChange={(e) => setChave(e.target.value)} />
        <button type="button" className="v7-conn-btn" disabled={ocupado || (!fone.trim() && !chave.trim())} onClick={salvar}>{ocupado ? 'Gravando…' : 'Salvar'}</button>
        {msg && <span className="v7-conn-status">{msg}</span>}
      </div>
    </div>
  </>;
}

// v22x36b-drive (decisão registrada): o card Google dispara o consent screen
// do Drive (OAuth). Antes de conectar, o client_secret precisa estar
// em config/drive_credentials.json (passo a passo no LEIA-ME).
export function GoogleCard() {
  const [estado, setEstado] = useState<'carregando' | 'desconectado' | 'conectado'>('carregando');
  const [secretPresente, setSecretPresente] = useState(false);
  const [secret, setSecret] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const [msg, setMsg] = useState('');

  async function atualizar() {
    try {
      const r = await fetch('/config/drive/status');
      const j = await r.json();
      setSecretPresente(Boolean(j && j.client_secret_presente));
      setEstado(j && j.conectado ? 'conectado' : 'desconectado');
    } catch { setEstado('desconectado'); }
  }
  useEffect(() => { atualizar(); }, []);

  async function gravarSecret() {
    setOcupado(true); setMsg('');
    try {
      const r = await fetch('/config/drive/client-secret', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ client_secret: secret }),
      });
      if (r.ok) { setSecret(''); setMsg('● Chave gravada no cofre'); atualizar(); }
      else { setMsg('✕ JSON inválido'); }
    } catch { setMsg('✕ Falha ao gravar'); }
    setOcupado(false);
  }

  async function conectar() {
    setOcupado(true); setMsg('');
    try {
      const r = await fetch('/config/drive/autorizar', { method: 'POST' });
      const j = await r.json();
      if (r.ok && j.ok) { setEstado('conectado'); setMsg('● Conectado ao Drive'); }
      else { setMsg('✕ ' + (j.detail || 'Falha ao autorizar')); }
    } catch { setMsg('✕ Falha ao autorizar'); }
    setOcupado(false);
    atualizar();
  }

  return (
    <div className="v7-conn-card">
      <span className="v7-ci" style={{ background: 'rgba(234,67,53,.15)' }}><svg width="15" height="15" viewBox="0 0 24 24"><path fill="#4285F4" d="M22.6 12.3c0-.8-.1-1.5-.2-2.3H12v4.5h6c-.3 1.4-1 2.5-2.2 3.3v2.8h3.6c2.1-1.9 3.2-4.8 3.2-8.3z" /><path fill="#34A853" d="M12 23c3 0 5.5-1 7.4-2.7l-3.6-2.8c-1 .7-2.3 1.1-3.8 1.1-2.9 0-5.4-2-6.3-4.6H2v2.9C3.9 20.4 7.6 23 12 23z" /><path fill="#FBBC05" d="M5.7 14c-.2-.7-.4-1.4-.4-2s.2-1.4.4-2V7.1H2A11 11 0 001 12c0 1.8.4 3.5 1.2 5l3.5-3z" /><path fill="#EA4335" d="M12 5.4c1.6 0 3.1.6 4.2 1.7l3.2-3.2C17.5 2.1 15 1 12 1 7.6 1 3.9 3.6 2 7.1l3.7 2.9c.9-2.7 3.4-4.6 6.3-4.6z" /></svg></span>
      <div><h3>Google</h3><p>Login único, para o backup na pasta privada do Drive.</p></div>
      <div className="v7-cc-act">
        {estado === 'conectado'
          ? <span className="v7-conn-status ok">● Conectado ao Drive</span>
          : !secretPresente
            ? <>
                <input className="v7-cfg-input" type="password" placeholder="Cole o JSON do client_secret..."
                  value={secret} onChange={(e) => setSecret(e.target.value)} />
                <button type="button" className="v7-conn-btn" disabled={ocupado || secret.trim().length < 20} onClick={gravarSecret}>
                  {ocupado ? 'Gravando…' : 'Gravar chave'}
                </button>
              </>
            : <button type="button" className="v7-conn-btn" disabled={ocupado} onClick={conectar}>
                {ocupado ? 'Conectando…' : 'Conectar →'}
              </button>}
        {estado === 'desconectado' && secretPresente && !msg &&
          <span className="v7-conn-status off">● Não conectado</span>}
        {msg && <span className="v7-conn-status">{msg}</span>}
      </div>
    </div>
  );
}

export function SenhaBackupRow() {
  const [estado, setEstado] = useState<EstadoSegredo>('carregando');
  const [valor, setValor] = useState('');
  const [editando, setEditando] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [msg, setMsg] = useState('');

  useEffect(() => {
    let vivo = true;
    fetch('/config/segredos/status-completo', { cache: 'no-store' })
      .then((r) => r.json())
      .then((j) => { if (vivo) setEstado(j && j.backup_senha ? 'gravado' : 'vazio'); })
      .catch(() => { if (vivo) setEstado('vazio'); });
    return () => { vivo = false; };
  }, []);

  async function salvar() {
    setOcupado(true); setMsg('');
    try {
      const r = await fetch('/config/segredos/backup-senha', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ segredo: valor }),
      });
      if (r.ok) {
        setEstado('gravado'); setEditando(false); setValor('');
        setMsg('● Gravada no cofre (nunca em arquivo)');
      } else {
        setMsg('✕ Mínimo de 12 caracteres');
      }
    } catch { setMsg('✕ Falha ao gravar'); }
    setOcupado(false);
  }

  return (
    <div className="v7-cfg-row">
      <span className="v7-ci"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><rect x="3" y="11" width="18" height="10" rx="2"/><path d="M7 11V7a5 5 0 0110 0v4"/></svg></span>
      <div><h3>Senha de Recuperação</h3><p>Sua chave para abrir o backup criptografado. Só você guarda.</p></div>
      <div className="v7-cfg-ctl">
        {estado === 'gravado' && !editando
          ? <>
              <span className="v7-conn-status ok">● Gravada no cofre</span>
              <button type="button" className="v7-conn-btn" disabled={ocupado} onClick={() => setEditando(true)}>Trocar</button>
            </>
          : <>
              <input className="v7-cfg-input" type="password" placeholder="Digite sua chave (mín. 12)..."
                value={valor} onChange={(e) => setValor(e.target.value)} />
              <button type="button" className="v7-conn-btn" disabled={ocupado || valor.length < 12} onClick={salvar}>
                {ocupado ? 'Gravando…' : 'Salvar'}
              </button>
            </>}
        {msg && <span className="v7-conn-status">{msg}</span>}
      </div>
    </div>
  );
}

type Prefs = {
  pasta_backup: string; retencao_dias: number; alertas_whatsapp: boolean;
  termos_cboe: boolean; concluida: boolean;
};

export function PrefsSection() {
  const [prefs, setPrefs] = useState<Prefs | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [msg, setMsg] = useState('');

  useEffect(() => {
    let vivo = true;
    fetch('/config/preferencias', { cache: 'no-store' })
      .then((r) => r.json())
      .then((j) => { if (vivo) setPrefs(j); })
      .catch(() => { if (vivo) setMsg('✕ Falha ao ler preferências'); });
    return () => { vivo = false; };
  }, []);

  async function gravar(parcial: Partial<Prefs>) {
    setOcupado(true); setMsg('');
    try {
      const r = await fetch('/config/preferencias', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(parcial),
      });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j.preferencias) setPrefs(j.preferencias);
      else setMsg('✕ Falha ao salvar');
    } catch { setMsg('✕ Falha ao salvar'); }
    setOcupado(false);
  }

  if (!prefs) return <div className="v7-cfg-row"><span className="v7-conn-status">Carregando preferências…</span></div>;

  return (
    <>
      <div className="v7-cfg-row">
        <span className="v7-ci"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 7a2 2 0 012-2h4l2 3h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/></svg></span>
        <div><h3>Pasta do Backup e Retenção</h3><p>Escolha onde salvar e por quanto tempo manter.</p></div>
        <div className="v7-cfg-ctl">
          <span className="v7-cfg-select"><svg width="11" height="11" viewBox="0 0 24 24"><path fill="#4285F4" d="M8.5 2L2 13.5l3.2 5.5L11.7 8z"/><path fill="#FBBC05" d="M8.5 2h7l3.2 5.5H11.7z"/><path fill="#34A853" d="M22 13.5l-3.3 5.5H8.4l3.3-5.5z"/></svg>{prefs.pasta_backup} ▾</span>
          <span className="v7-seg">
            {[7, 30, 90].map((d) => (
              <b key={d} className={prefs.retencao_dias === d ? 'on' : ''}
                onClick={() => gravar({ retencao_dias: d })}>{d} dias</b>
            ))}
          </span>
        </div>
      </div>
      <div className="v7-cfg-row">
        <span className="v7-ci" style={{ background: 'rgba(34,197,94,.14)', color: '#4ade80' }}><svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2a10 10 0 00-8.6 15.1L2 22l5.1-1.3A10 10 0 1012 2zm5.5 14.1c-.2.7-1.3 1.3-1.9 1.3-.5.1-1.1.2-3.3-.7-2.8-1.1-4.6-4-4.7-4.2-.1-.2-1.1-1.5-1.1-2.9s.7-2 1-2.3c.2-.3.5-.3.7-.3h.5c.2 0 .4 0 .6.4l.9 2.1c.1.2.1.4 0 .6l-.4.6-.5.5c-.1.2-.3.3-.1.6.2.3.8 1.3 1.7 2.1 1.2 1.1 2.2 1.4 2.5 1.5.3.1.5.1.7-.1l1-1.2c.2-.3.4-.2.7-.1l2 1c.3.1.5.2.6.4 0 .1 0 .7-.2 1.4z"/></svg></span>
        <div><h3>Alertas de Queda (+10 min) no WhatsApp</h3><p>Receba notificações de quedas de mercado.</p></div>
        <div className="v7-cfg-ctl"><span className="v7-seg">
          <b className={prefs.alertas_whatsapp ? 'on' : ''} onClick={() => gravar({ alertas_whatsapp: true })}>Sim</b>
          <b className={!prefs.alertas_whatsapp ? 'on' : ''} onClick={() => gravar({ alertas_whatsapp: false })}>Não</b>
        </span></div>
      </div>
      <div className="v7-cfg-row">
        <span className="v7-ci"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8l-6-6z"/><path d="M14 2v6h6M9 13h6M9 17h6"/></svg></span>
        <div><h3>Termos e Condições</h3><p>Após ler, aceite os termos da CBOE.</p></div>
        <div className="v7-cfg-ctl">
          <label className="v7-chk" onClick={() => { const aceito = !prefs.termos_cboe; gravar({ termos_cboe: aceito }); fetch('/config/primeiro-uso/termos', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ aceito }) }).catch(() => {}); }}><i className={prefs.termos_cboe ? 'on' : ''}></i>Entendi que os dados de mercado vem de fontes publicas (Deriv e FRED/St. Louis Fed), cada uma com sua licenca</label>
        </div>
      </div>
      <RestauroRow />
      <FinalizarRow prefs={prefs} ocupado={ocupado} msg={msg} onFinalizar={() => gravar({ concluida: true })} />
    </>
  );
}

function FinalizarRow(props: { prefs: Prefs; ocupado: boolean; msg: string; onFinalizar: () => void; }) {
  return (
    <>
      <button type="button" className="v7-btn-finish" disabled={props.ocupado} onClick={props.onFinalizar}>
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M4.5 16.5c-1.5 1.3-2 5-2 5s3.7-.5 5-2c.7-.8.7-2 0-2.8-.8-.7-2.1-.7-3 .8z"/><path d="M12 15l-3-3a22 22 0 012-3.9A12.7 12.7 0 0122 2c0 2.7-.9 7.4-5.5 11a22.3 22.3 0 01-4.5 2z"/><path d="M9 12H4s.5-3.8 8-9c0 0 1.9 4.6-3 9z"/><path d="M12 15v5s3.8-.5 9-8c0 0-4.6-1.9-9 3z"/></svg>
        {props.prefs.concluida ? '✓ Configuração concluída' : 'Finalizar Configuração →'}
      </button>
      {props.msg && <span className="v7-conn-status">{props.msg}</span>}
    </>
  );
}

type EstadoRestauro = 'carregando' | 'pendente' | 'ok' | 'falha';

function RestauroRow() {
  const [estado, setEstado] = useState<EstadoRestauro>('carregando');
  const [motivo, setMotivo] = useState('');
  const [ocupado, setOcupado] = useState(false);

  useEffect(() => {
    let vivo = true;
    fetch('/config/primeiro-uso/status', { cache: 'no-store' })
      .then((r) => r.json())
      .then((j) => {
        const e = j && j.etapas && j.etapas.backup_recovery;
        if (vivo) setEstado(e && e.status === 'ok' ? 'ok' : e && e.status === 'falha' ? 'falha' : 'pendente');
      })
      .catch(() => { if (vivo) setEstado('pendente'); });
    return () => { vivo = false; };
  }, []);

  async function testar() {
    setOcupado(true); setMotivo('');
    try {
      const r = await fetch('/config/primeiro-uso/teste-restore', { method: 'POST' });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j.ok === true) setEstado('ok');
      else { setEstado('falha'); setMotivo(String(j.motivo || 'falha')); }
    } catch { setEstado('falha'); setMotivo('sem_resposta'); }
    setOcupado(false);
  }

  return (
    <div className="v7-cfg-row">
      <span className="v7-ci"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 12a9 9 0 109-9"/><path d="M3 4v5h5"/></svg></span>
      <div><h3>Teste de Recuperação</h3><p>Cria um backup de amostra e restaura numa pasta isolada. Não toca nos seus dados.</p></div>
      <div className="v7-cfg-ctl">
        <span className="v7-conn-status">
          {estado === 'ok' ? '● Restauração verificada'
            : estado === 'falha' ? '✕ Falhou' + (motivo ? ' (' + motivo + ')' : '')
            : estado === 'carregando' ? 'Verificando…' : 'Ainda não testado'}
        </span>
        <button type="button" className="v7-btn" disabled={ocupado} onClick={testar}>{ocupado ? 'Testando…' : 'Testar recuperação'}</button>
      </div>
    </div>
  );
}
