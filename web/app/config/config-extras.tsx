'use client';
// v22x36b-config (decisão registrada): campos FUNCIONAIS da Configuracao
// Inicial. Segredos (senha de recuperacao, chaves) vao DIRETO para o
// Credential Manager do Windows via /config/segredos/* (nunca em
// arquivo/log/tela). Preferencias (pasta/retencao/alertas/termos) vao
// para o config local via /config/preferencias. Finalizar marca a
// configuracao como concluida (o app roda com o que esta no cofre).
import { useEffect, useRef, useState } from 'react';
import BackupAviso from '../BackupAviso';
import SaudeAviso from '../SaudeAviso';
import RecusasAviso from '../RecusasAviso';
import ErrosAba from '../ErrosAba';
import RaioXAba from '../RaioXAba';
import MarketCards from '../MarketCards';
import { adaptRelayStatus, adaptRelayTrades, placarBreakeven } from '../../lib/relay-painel';
import type { RecortesRelatorio, RecorteBalde } from '../../lib/relay-painel';
import { lerRemoverEntradasForcadas, corpoRemoverEntradasForcadas, lerVolExtremaSombra, corpoVolExtremaSombra, temVolExtremaSombra, lerRegra20Sombra, corpoRegra20Sombra, temRegra20Sombra, lerKellyGate, corpoKellyGate, temKellyGate } from '../../lib/ajustes-demo96';
import { agregaInvalidParse } from '../../lib/invalid-parse-painel';
import type { InvalidParseContagem } from '../../lib/invalid-parse-painel';
import { isFaixaAmostraInsuficiente } from '../../lib/calibracao-faixa-painel';
import { FOREX_PARES, rotuloPar } from '../../lib/forex-pares';
import { useI18n } from '../I18nProvider';
import type { Lang } from '../../lib/i18n';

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


// Lancamento publico: primeira abertura coleta idioma/fuso do usuario,
// URL do Kaggle dele (opcional), canal de atualizacao e relay online
// opcional. Banco padrao: SQLite local; Google/Drive opcional.
export function PrimeiraAberturaSection() {
  const { lang, setLang } = useI18n();
  const [prefs, setPrefs] = useState<any>(null);
  const [msg, setMsg] = useState('');
  useEffect(() => {
    fetch('/config/preferencias', { cache: 'no-store' }).then((r) => r.json())
      .then((j) => { setPrefs(j); if (j && ['pt','en','es'].includes(j.idioma)) setLang(j.idioma as Lang); }).catch(() => {});
  }, []);
  async function gravar(parcial: any) {
    const r = await fetch('/config/preferencias', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(parcial) });
    const j = await r.json().catch(() => ({}));
    if (r.ok && j.preferencias) { setPrefs(j.preferencias); setMsg('● Salvo'); }
    else setMsg('✕ Valor recusado');
  }
  if (!prefs) return null;
  return <>
    <div className="v7-cfg-sub"><h3>Primeira abertura</h3><p>Suas contas e chaves ficam no seu PC (cofre do Windows + banco SQLite local). Google/Drive e painel online são opcionais.</p></div>
    <div className="v7-cfg-row"><div><h3>Idioma e fuso horário</h3><p>Idioma da interface e fuso usado nos relatórios.</p></div>
      <div className="v7-cfg-ctl">
        <select className="v7-cfg-input" value={lang} onChange={(e) => { const idioma = e.target.value as Lang; setLang(idioma); gravar({ idioma }); }}>
          <option value="pt">Português</option><option value="en">English</option><option value="es">Español</option>
        </select>
        <input className="v7-cfg-input" defaultValue={prefs.fuso_horario || 'UTC'} placeholder="Ex.: America/Sao_Paulo"
          onBlur={(e) => gravar({ fuso_horario: e.target.value.trim() })} />
      </div></div>
    <div className="v7-cfg-row"><div><h3>Kaggle (opcional)</h3><p>URL do seu notebook gratuito para volume de IA. Vazio = desligado.</p></div>
      <div className="v7-cfg-ctl"><input className="v7-cfg-input" defaultValue={prefs.kaggle_url || ''} placeholder="https://..."
        onBlur={(e) => gravar({ kaggle_url: e.target.value.trim() })} /></div></div>
    <div className="v7-cfg-row"><div><h3>Canal de atualização</h3><p>Repositório oficial de releases (dono/repo). Você pode trocar.</p></div>
      <div className="v7-cfg-ctl"><input className="v7-cfg-input" defaultValue={prefs.updater_repo || ''} placeholder="dono/repo"
        onBlur={(e) => gravar({ updater_repo: e.target.value.trim() })} /></div></div>
    <div className="v7-cfg-row"><div><h3>Painel online (relay)</h3><p>Opcional: só ligue se configurou seu próprio Supabase/Vercel (guia no repositório). Desligado, tudo fica local.</p></div>
      <div className="v7-cfg-ctl"><span className="v7-seg">
        <b className={prefs.relay_online ? 'on' : ''} onClick={() => gravar({ relay_online: true, armazenamento: 'relay_opcional' })}>Ligado</b>
        <b className={!prefs.relay_online ? 'on' : ''} onClick={() => gravar({ relay_online: false, armazenamento: 'sqlite_local' })}>Só local</b>
      </span></div></div>
    {msg && <span className="v7-conn-status">{msg}</span>}
    <div className="v7-conn-grid">
      <SegredoCard nome="token-real" titulo="Token Deriv REAL (opcional)" descricao="Só grava no cofre; nunca ativa REAL sozinho. Ativar é clique seu, depois." placeholder="Cole o token REAL da sua conta..." icone={<span style={{ fontWeight: 700 }}>R</span>} />
    </div>
  </>;
}

// Exportar/Importar configuracao: preferencias podem ir sem senha;
// o cofre SO vai cifrado com senha definida no export (min. 12).
// Importar pede a senha e restaura no PC novo. Nunca segredo em claro.
export function ExportImportSection() {
  const [senha, setSenha] = useState('');
  const [incluirCofre, setIncluirCofre] = useState(true);
  const [msg, setMsg] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const arquivoRef = useRef<HTMLInputElement>(null);

  async function exportar() {
    setOcupado(true); setMsg('');
    try {
      const r = await fetch('/config/exportar', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ incluir_cofre: incluirCofre, senha }),
      });
      if (!r.ok) { setMsg('✕ Exportação recusada (senha de pelo menos 12 caracteres para incluir o cofre)'); }
      else {
        const blob = await r.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = 'omni-configuracao.json'; a.click();
        URL.revokeObjectURL(url);
        setMsg('● Arquivo exportado');
      }
    } catch { setMsg('✕ Falha ao exportar'); }
    setOcupado(false);
  }

  async function importar(file: File) {
    setOcupado(true); setMsg('');
    try {
      const texto = await file.text();
      const r = await fetch('/config/importar', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ arquivo: texto, senha }),
      });
      const j = await r.json().catch(() => ({}));
      if (r.ok) setMsg('● Configuração importada (' + ((j.segredos_importados || []).length) + ' segredos restaurados no cofre)');
      else setMsg('✕ Importação recusada (senha incorreta ou arquivo inválido)');
    } catch { setMsg('✕ Falha ao importar'); }
    setOcupado(false);
  }

  return <>
    <div className="v7-cfg-sub"><h3>Exportar / Importar configuração</h3><p>Leve suas configurações para um PC novo num arquivo. As preferências podem ir sem senha; o cofre (tokens e chaves) só vai cifrado com a senha que você definir aqui — guarde a senha, sem ela o cofre não abre.</p></div>
    <div className="v7-cfg-row"><div><h3>Incluir cofre (tokens e chaves)</h3><p>Cifrado com AES-256-GCM; nunca em claro no arquivo.</p></div>
      <div className="v7-cfg-ctl"><span className="v7-seg">
        <b className={incluirCofre ? 'on' : ''} onClick={() => setIncluirCofre(true)}>Incluir</b>
        <b className={!incluirCofre ? 'on' : ''} onClick={() => setIncluirCofre(false)}>Só preferências</b>
      </span></div></div>
    <div className="v7-cfg-row"><div><h3>Senha do arquivo</h3><p>Obrigatória para incluir o cofre e para importar um arquivo com cofre. Mínimo de 12 caracteres.</p></div>
      <div className="v7-cfg-ctl">
        <input className="v7-cfg-input" type="password" value={senha} placeholder="Defina a senha do arquivo..."
          onChange={(e) => setSenha(e.target.value)} />
        <button type="button" className="v7-conn-btn" disabled={ocupado || (incluirCofre && senha.length < 12)} onClick={exportar}>Exportar</button>
        <button type="button" className="v7-conn-btn" disabled={ocupado} onClick={() => arquivoRef.current?.click()}>Importar</button>
        <input ref={arquivoRef} type="file" accept=".json,application/json" style={{ display: 'none' }}
          onChange={(e) => { const f = e.target.files?.[0]; if (f) importar(f); e.target.value = ''; }} />
      </div></div>
    {msg && <span className="v7-conn-status">{msg}</span>}
  </>;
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
      <div><h3>Supabase (relay)</h3><p>{gravados > 0 ? '● ' + gravados + '/3 gravados' : 'Project URL, chave service_role e segredo HMAC (a anon nao le nada: RLS ligado, zero policies)'}</p></div>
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
// do Drive (OAuth). Antes de conectar, cole o JSON do client_secret
// no card: vai direto ao cofre do Windows, sem arquivo em disco
// (passo a passo em docs/CONFIG-DRIVE-OAUTH.md).
export function GoogleCard() {
  const [estado, setEstado] = useState<'carregando' | 'desconectado' | 'conectado' | 'indisponivel'>('carregando');
  const [secretPresente, setSecretPresente] = useState(false);
  const [secret, setSecret] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const [msg, setMsg] = useState('');

  async function atualizar() {
    try {
      const r = await fetch('/config/drive/status');
      if (!r.ok) throw new Error('status'); // bug 11: 404 nao e desconectado
      const j = await r.json();
      setSecretPresente(Boolean(j && j.client_secret_presente));
      setEstado(j && j.conectado ? 'conectado' : 'desconectado');
    } catch { setEstado('indisponivel'); }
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
          : estado === 'indisponivel'
            ? <span className="v7-conn-status off">○ Status indisponível</span>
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
  // bug 11: concluida=true com etapa obrigatoria pendente nao pode
  // parecer tudo pronto; mostra quantas faltam ao lado do concluida.
  const [pendentes, setPendentes] = useState<number | null>(null);
  useEffect(() => {
    let vivo = true;
    fetch('/config/primeiro-uso/status', { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => { if (vivo) setPendentes(Array.isArray(j?.etapas_pendentes) ? j.etapas_pendentes.length : null); })
      .catch(() => {});
    return () => { vivo = false; };
  }, []);
  return (
    <>
      <button type="button" className="v7-btn-finish" disabled={props.ocupado || Boolean(pendentes)} onClick={props.onFinalizar}>
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M4.5 16.5c-1.5 1.3-2 5-2 5s3.7-.5 5-2c.7-.8.7-2 0-2.8-.8-.7-2.1-.7-3 .8z"/><path d="M12 15l-3-3a22 22 0 012-3.9A12.7 12.7 0 0122 2c0 2.7-.9 7.4-5.5 11a22.3 22.3 0 01-4.5 2z"/><path d="M9 12H4s.5-3.8 8-9c0 0 1.9 4.6-3 9z"/><path d="M12 15v5s3.8-.5 9-8c0 0-4.6-1.9-9 3z"/></svg>
        {props.prefs.concluida
          ? '✓ Configuração concluída' + (pendentes ? ` · ${pendentes} etapa(s) pendente(s)` : '')
          : pendentes ? `Finalizar bloqueado · ${pendentes} etapa(s) obrigatória(s) pendente(s)` : 'Finalizar Configuração →'}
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

// ---------------------------------------------------------------------------
// ui/painel-novo (item 4): secoes novas da engrenagem (/config). Tudo que
// nao esta na referencia foi para ca: operacao, stake manual, limites,
// recusas do REAL, flags, paineis anteriores, diagnostico e legado.
// ---------------------------------------------------------------------------

const percentCfg = (n: number | null | undefined) => typeof n === 'number' ? `${(n * 100).toFixed(0)}%` : 'Indisponível';
const reasonsCfg: Record<string, string> = { clear: 'Sem bloqueio observado', market_closed: 'Mercado fechado', broker_unknown: 'Corretora indisponível', calendar_unknown: 'Calendário indisponível', high_impact_news: 'Notícia High: janela -15/+30 min', inconclusive: 'Leitura inconclusiva', official_calendar: 'Calendário oficial (ECB/FOMC/BEA): janela de evento', official_calendar_invalid: 'Calendário oficial inválido', calendars_unavailable: 'Nenhum calendário disponível: entrada bloqueada' };

// Curva do saldo DEMO (movida do painel principal; mesma regra: so
// lucro REAL por trade, com marca por operacao liquidada).
function BalanceCurve({ ops, saldoAtual }: { ops: Array<{ decided_at: number; profit: number; result: string }>; saldoAtual: number | null }) {
  const W = 736, H = 26, pad = 4;
  if (ops.length < 2) return <div className="v7-curva v7-curva-vazia">curva do saldo aguardando 2+ operações com lucro real</div>;
  const ord = ops.slice().sort((a, b) => a.decided_at - b.decided_at);
  const lucros = ord.map(o => o.profit);
  const total = lucros.reduce((a, b) => a + b, 0);
  const fim = typeof saldoAtual === 'number' ? saldoAtual : total;
  const pontos = ord.map((o, i) => { const ac = lucros.slice(0, i + 1).reduce((a, b) => a + b, 0); return { x: i, y: fim - (total - ac), r: o.result }; });
  const ys = pontos.map(p => p.y); const ini = fim - total; ys.push(ini);
  const hi = Math.max(...ys), lo = Math.min(...ys), range = hi - lo || 1;
  const px = (i: number) => pad + i * (W - 2 * pad) / Math.max(1, ord.length - 1);
  const py = (v: number) => pad + (1 - (v - lo) / range) * (H - 2 * pad);
  const path = `M ${px(-1 + 1) - pad} ${py(ini)} ` + pontos.map((p, i) => `L ${px(i)} ${py(p.y)}`).join(' ');
  return <svg className="v7-curva" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Curva do saldo DEMO">
    <path d={path} fill="none" stroke="#bd8cff" strokeWidth="1.5" />
    {pontos.map((p, i) => <circle key={i} cx={px(i)} cy={py(p.y)} r="2.6" fill={p.r === 'win' ? '#43d17c' : p.r === 'loss' ? '#ff5d7e' : '#a7aac5'} />)}
  </svg>;
}

// ui/painel-novo: Operacao — remover entradas forcadas + volatilidade
// extrema na sombra + par em exibicao.
// Item 32: o toggle escreve demo96_sem_entradas_forcadas por POST
// /config/preferencias (config_local, default False); o runner le a cada
// ciclo e aplica na proxima borda. Sem servidor local (ex.: Vercel), o
// POST falha e vale so o espelho local, com aviso.
// Item 21: mesmo canal e mesmo padrao para demo96_vol_extrema_sombra
// (default False); sinais em volatilidade extrema vao para a sombra.
// Regra 20: mesmo canal para regra20_sombra_confianca_fraca (default
// False = DESLIGADA de fabrica; confianca fraca compra no tier metade,
// ligado manda conf<0.55 e 0.55-0.65 lateral para a sombra).
export function OperacaoSection() {
  const [remover, setRemover] = useState(false);
  const [volExtrema, setVolExtrema] = useState(false);
  const [regra20, setRegra20] = useState(false);
  const [kellyGate, setKellyGate] = useState(false);
  const [conta, setConta] = useState<string>('DEMO');
  const [par, setPar] = useState('frxEURUSD');
  const [msgRemover, setMsgRemover] = useState('');
  const [msgVolExtrema, setMsgVolExtrema] = useState('');
  const [msgRegra20, setMsgRegra20] = useState('');
  const [msgKellyGate, setMsgKellyGate] = useState('');
  useEffect(() => {
    try {
      setRemover(window.localStorage.getItem('odt_remover_entradas_forcadas') === '1');
      setVolExtrema(window.localStorage.getItem('odt_vol_extrema_sombra') === '1');
      setRegra20(window.localStorage.getItem('odt_regra20_sombra') === '1');
      setKellyGate(window.localStorage.getItem('odt_kelly_gate') === '1');
      const salvo = window.localStorage.getItem('odt_par_exibicao');
      if (salvo && FOREX_PARES.includes(salvo as any)) setPar(salvo);
    } catch { /* ignore */ }
    // A verdade vem do motor (config-local.json); o espelho local so vale
    // quando nao ha servidor local para ler. Fail-safe (item 21): a chave
    // so sobrescreve o espelho local se o motor a trouxer; ausente = o
    // motor nunca gravou, e o toggle nao pisca para OFF.
    fetch('/config/preferencias', { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => { if (j) { setRemover(lerRemoverEntradasForcadas(j)); if (temVolExtremaSombra(j)) setVolExtrema(lerVolExtremaSombra(j)); if (temRegra20Sombra(j)) setRegra20(lerRegra20Sombra(j)); if (temKellyGate(j)) setKellyGate(lerKellyGate(j)); } })
      .catch(() => { /* sem servidor local: vale o espelho local */ });
    (async () => {
      try {
        const [r1, r2] = await Promise.all([
          fetch('/api/forex/relay/status', { cache: 'no-store' }),
          fetch('/api/forex/relay/trades?limit=50', { cache: 'no-store' }),
        ]);
        if (!r1.ok || !r2.ok) return;
        const sj = await r1.json(); const tj = await r2.json();
        const v = adaptRelayStatus(sj, tj, 'frxEURUSD', Date.now() / 1000);
        if (v && typeof v.conta === 'string') setConta(v.conta);
      } catch { /* sem dado do relay */ }
    })();
  }, []);
  async function alternarRemover() {
    const novo = !remover;
    setRemover(novo);
    try { window.localStorage.setItem('odt_remover_entradas_forcadas', novo ? '1' : '0'); } catch { /* ignore */ }
    // Escreve a chave no motor; a resposta traz as preferencias gravadas
    // (fonte da verdade). Sem servidor local, o estado fica so local.
    setMsgRemover('');
    try {
      const r = await fetch('/config/preferencias', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpoRemoverEntradasForcadas(novo)) });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j && j.preferencias) setRemover(lerRemoverEntradasForcadas(j.preferencias));
      else setMsgRemover('Sem conexão com o motor — preferência só local.');
    } catch { setMsgRemover('Sem conexão com o motor — preferência só local.'); }
  }
  async function alternarVolExtrema() {
    const anterior = volExtrema;
    const novo = !anterior;
    // Otimista: a UI muda na hora; o POST confirma (ou desfaz) depois.
    setVolExtrema(novo);
    try { window.localStorage.setItem('odt_vol_extrema_sombra', novo ? '1' : '0'); } catch { /* ignore */ }
    // Escreve a chave no motor; a resposta traz as preferencias gravadas
    // (fonte da verdade). Sem servidor local, o estado fica so local.
    setMsgVolExtrema('');
    try {
      const r = await fetch('/config/preferencias', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpoVolExtremaSombra(novo)) });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j && j.preferencias) setVolExtrema(lerVolExtremaSombra(j.preferencias));
      else {
        if (!r.ok) {
          // O motor recusou a escrita (ex.: 422): rollback ao anterior
          // para a UI nao divergir do motor.
          setVolExtrema(anterior);
          try { window.localStorage.setItem('odt_vol_extrema_sombra', anterior ? '1' : '0'); } catch { /* ignore */ }
        }
        setMsgVolExtrema('Sem conexão com o motor — preferência só local.');
      }
    } catch {
      // Sem servidor local (ex.: Vercel): vale o espelho local, sem
      // rollback — o estado otimista fica como preferencia local.
      setMsgVolExtrema('Sem conexão com o motor — preferência só local.');
    }
  }
  async function alternarRegra20() {
    const anterior = regra20;
    const novo = !anterior;
    setRegra20(novo);
    try { window.localStorage.setItem('odt_regra20_sombra', novo ? '1' : '0'); } catch { /* ignore */ }
    setMsgRegra20('');
    try {
      const r = await fetch('/config/preferencias', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpoRegra20Sombra(novo)) });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j && j.preferencias) setRegra20(lerRegra20Sombra(j.preferencias));
      else {
        if (!r.ok) {
          setRegra20(anterior);
          try { window.localStorage.setItem('odt_regra20_sombra', anterior ? '1' : '0'); } catch { /* ignore */ }
        }
        setMsgRegra20('Sem conexão com o motor — preferência só local.');
      }
    } catch {
      setMsgRegra20('Sem conexão com o motor — preferência só local.');
    }
  }
  async function alternarKellyGate() {
    const anterior = kellyGate;
    const novo = !anterior;
    setKellyGate(novo);
    try { window.localStorage.setItem('odt_kelly_gate', novo ? '1' : '0'); } catch { /* ignore */ }
    setMsgKellyGate('');
    try {
      const r = await fetch('/config/preferencias', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpoKellyGate(novo)) });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j && j.preferencias) setKellyGate(lerKellyGate(j.preferencias));
      else {
        if (!r.ok) {
          setKellyGate(anterior);
          try { window.localStorage.setItem('odt_kelly_gate', anterior ? '1' : '0'); } catch { /* ignore */ }
        }
        setMsgKellyGate('Sem conexão com o motor — preferência só local.');
      }
    } catch {
      setMsgKellyGate('Sem conexão com o motor — preferência só local.');
    }
  }
  function trocarPar(v: string) {
    setPar(v);
    try { window.localStorage.setItem('odt_par_exibicao', v); } catch { /* ignore */ }
  }
  return <>
    <div className="v7-cfg-sub"><h3>Operação</h3><p>Regras de entrada e o par em exibição no painel.</p></div>
    <div className="v7-cfg-secao">
      <div className="v7-cfg-row">
        <div><h3>Remover entradas forçadas</h3><p>Conta atual: {conta}. Vale a partir da próxima borda. Desligado por padrão.</p></div>
        <div className="v7-cfg-ctl">
          <span className="v7-conn-status">{remover ? '● Ligado' : '○ Desligado'}</span>
          <button type="button" className={'v7-switch' + (remover ? ' on' : '')} role="switch" aria-checked={remover} aria-label="Remover entradas forçadas" onClick={alternarRemover} />
        </div>
      </div>
      {msgRemover ? <p className="v7-stub">{msgRemover}</p> : null}
      <div className="v7-cfg-row">
        <div><h3>Volatilidade extrema na sombra</h3><p>Item 21: sinais em volatilidade extrema vão para a sombra, sem comprar. Vale a partir da próxima borda. Desligado por padrão.</p></div>
        <div className="v7-cfg-ctl">
          <span className="v7-conn-status">{volExtrema ? '● Ligado' : '○ Desligado'}</span>
          <button type="button" className={'v7-switch' + (volExtrema ? ' on' : '')} role="switch" aria-checked={volExtrema} aria-label="Volatilidade extrema na sombra" onClick={alternarVolExtrema} />
        </div>
      </div>
      {msgVolExtrema ? <p className="v7-stub">{msgVolExtrema}</p> : null}
      <div className="v7-cfg-row">
        <div><h3>Filtrar sinais fracos (só observar)</h3><p>Entradas com confiança baixa (abaixo de 0,55, ou até 0,65 com mercado lateral) são só registradas, sem operar.</p></div>
        <div className="v7-cfg-ctl">
          <span className="v7-conn-status">{regra20 ? '● Ligado' : '○ Desligado'}</span>
          <button type="button" className={'v7-switch' + (regra20 ? ' on' : '')} role="switch" aria-checked={regra20} aria-label="Filtrar sinais fracos (só observar)" onClick={alternarRegra20} />
        </div>
      </div>
      {msgRegra20 ? <p className="v7-stub">{msgRegra20}</p> : null}
      <div className="v7-cfg-row">
        <div><h3>Gate Kelly (stake por saldo)</h3><p>Desligado por padrão: valor da entrada fixo. Ligado, o motor só libera a base por saldo depois do histórico mínimo de operações liquidadas com acerto acima do ponto de equilíbrio.</p></div>
        <div className="v7-cfg-ctl">
          <span className="v7-conn-status">{kellyGate ? '● Ligado' : '○ Desligado'}</span>
          <button type="button" className={'v7-switch' + (kellyGate ? ' on' : '')} role="switch" aria-checked={kellyGate} aria-label="Gate Kelly (stake por saldo)" onClick={alternarKellyGate} />
        </div>
      </div>
      {msgKellyGate ? <p className="v7-stub">{msgKellyGate}</p> : null}
      <div className="v7-cfg-row">
        <div><h3>Par em exibição</h3><p>O par que o painel mostra (status.symbol). O seletor de 25 pares mora aqui, não na tela principal.</p></div>
        <div className="v7-cfg-ctl">
          <select className="v7-cfg-input" aria-label="Par em exibição" value={par} onChange={(e) => trocarPar(e.target.value)}>
            {FOREX_PARES.map((p) => <option key={p} value={p}>{rotuloPar(p)}</option>)}
          </select>
        </div>
      </div>
    </div>
  </>;
}

// ui/painel-novo: stake manual do forex — mesmo handler do painel
// antigo (POST /api/forex/relay/command set_stake na Vercel, ou
// /api/forex/stake no PC). A corretora valida min/max antes de ativar.
export function StakeSection() {
  const [stakeInput, setStakeInput] = useState('');
  const [stakeAtual, setStakeAtual] = useState<string | null>(null);
  const [stakePendente, setStakePendente] = useState<string | null>(null);
  const [ehRelay, setEhRelay] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [msg, setMsg] = useState('');
  useEffect(() => {
    let vivo = true;
    async function ler() {
      try {
        const [r1, r2] = await Promise.all([
          fetch('/api/forex/relay/status', { cache: 'no-store' }),
          fetch('/api/forex/relay/trades?limit=50', { cache: 'no-store' }),
        ]);
        if (!r1.ok || !r2.ok) return;
        const sj = await r1.json(); const tj = await r2.json();
        const v = adaptRelayStatus(sj, tj, 'frxEURUSD', Date.now() / 1000);
        if (vivo && v) {
          setEhRelay(true);
          setStakeAtual(typeof v.stake_usd === 'string' ? v.stake_usd : null);
          setStakePendente(typeof (v as any).stake_usd_pendente === 'string' ? (v as any).stake_usd_pendente : null);
        }
      } catch { /* sem dado do relay */ }
    }
    ler();
    const id = setInterval(ler, 10000);
    return () => { vivo = false; clearInterval(id); };
  }, []);
  async function salvarStake() {
    setOcupado(true); setMsg('');
    const valor = stakeInput.trim().replace(',', '.');
    try {
      if (ehRelay) {
        const r = await fetch('/api/forex/relay/command', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind: 'set_stake', payload: { stake_usd: valor } }) });
        const j = await r.json().catch(() => ({}));
        setMsg(r.ok ? 'Valor da entrada enviado ao motor. A corretora valida o mínimo/máximo antes de ativar.' : ('Falha ao enfileirar: ' + (j.detail || r.status)));
      } else {
        const r = await fetch('/api/forex/stake', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ stake_usd: valor }) });
        const j = await r.json().catch(() => ({}));
        setMsg(r.ok ? 'Valor da entrada enviado ao motor. A corretora valida o mínimo/máximo antes de ativar.' : ('Rota local indisponível: ' + (j.detail || r.status)));
      }
    } catch { setMsg('Sem conexão com a rota de valor da entrada.'); }
    finally { setOcupado(false); }
  }
  return <>
    <div className="v7-cfg-sub"><h3>Valor da entrada (stake)</h3><p>Stake manual do forex, por sessão. Em DEMO muda direto; REAL segue só por clique humano.</p></div>
    <div className="v7-cfg-secao">
      <div className="v7-cfg-row">
        <div><h3>Stake atual</h3><p>US$ {stakeAtual ?? '1'}{stakePendente ? ` · validando US$ ${stakePendente}` : ''}. A corretora valida o mínimo/máximo antes de ativar.</p></div>
        <div className="v7-cfg-ctl">
          <input className="v7-cfg-input" value={stakeInput} onChange={(e) => setStakeInput(e.target.value)} placeholder="1.00" inputMode="decimal" aria-label="Valor da entrada em dólares" />
          <button type="button" className="v7-conn-btn" disabled={ocupado || !/^[0-9]{1,6}([.,][0-9]{1,2})?$/.test(stakeInput.trim())} onClick={salvarStake}>{ocupado ? 'Enviando…' : 'Salvar'}</button>
        </div>
      </div>
      {msg && <p>{msg}</p>}
    </div>
  </>;
}

// ui/painel-novo: limites de perda manuais (item 9).
// Sessao e diario sao mutuamente exclusivos (o motor recusa os dois
// juntos): preencher um campo desabilita o outro; o Salvar so envia
// um por vez. Vazio = desligado ('sem valor, sem limite'). Em REAL,
// Salvar/Desligar pede confirmacao na tela; o comando leva origem
// 'humano' + confirmacao_ts (o relay verifica de verdade, nao so a
// UI). Limite menor que a stake e so um AVISO (a sessao continua; o
// painel/log mostram 'limite de perda menor que 1 entrada') — nao
// recusa a sessao. Canal: relay/command no painel online, ou a rota
// local /api/forex/limite na engrenagem do PC (issue 65), mesma fila
// de pendente do motor.
export function LimitesSection() {
  const [sessaoInput, setSessaoInput] = useState('');
  const [diarioInput, setDiarioInput] = useState('');
  const [sessaoAtual, setSessaoAtual] = useState<string | null>(null);
  const [sessaoPendente, setSessaoPendente] = useState<string | null>(null);
  const [diarioAtual, setDiarioAtual] = useState<string | null>(null);
  const [diarioPendente, setDiarioPendente] = useState<string | null>(null);
  const [ehRelay, setEhRelay] = useState(false);
  const [ehLocal, setEhLocal] = useState(false);
  const [realAtivo, setRealAtivo] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [msg, setMsg] = useState('');
  const [confirmando, setConfirmando] = useState<{ kind: 'set_limite_diario' | 'set_limite_sessao'; valor: string } | null>(null);
  useEffect(() => {
    let vivo = true;
    async function ler() {
      try {
        const r1 = await fetch('/api/forex/relay/status', { cache: 'no-store' });
        if (r1.ok) {
          const sj = await r1.json();
          const v = adaptRelayStatus(sj, [], 'frxEURUSD', Date.now() / 1000);
          if (vivo && v) {
            setEhRelay(true);
            setSessaoAtual(v.limite_perda_sessao_usd);
            setSessaoPendente(v.limite_perda_sessao_usd_pendente);
            setDiarioAtual(v.limite_perda_diaria_usd);
            setDiarioPendente(v.limite_perda_diaria_usd_pendente);
            setRealAtivo(v.real_ativo);
            return;
          }
        }
        // sem relay: engrenagem local le o estado direto do motor
        const r2 = await fetch('/api/forex/limite', { cache: 'no-store' });
        if (!r2.ok) return;
        const lj = await r2.json();
        if (vivo && lj && lj.ok) {
          setEhLocal(true);
          setSessaoAtual(typeof lj.limite_perda_sessao_usd === 'string' ? lj.limite_perda_sessao_usd : null);
          setSessaoPendente(typeof lj.limite_perda_sessao_usd_pendente === 'string' ? lj.limite_perda_sessao_usd_pendente : null);
          setDiarioAtual(typeof lj.limite_perda_diaria_usd === 'string' ? lj.limite_perda_diaria_usd : null);
          setDiarioPendente(typeof lj.limite_perda_diaria_usd_pendente === 'string' ? lj.limite_perda_diaria_usd_pendente : null);
          setRealAtivo(lj.real_ativo === true);
        }
      } catch { /* sem dado do relay */ }
    }
    ler();
    const id = setInterval(ler, 10000);
    return () => { vivo = false; clearInterval(id); };
  }, []);
  function normalizar(v: string) { return v.trim().replace(',', '.'); }
  function valorValido(v: string) {
    const n = normalizar(v);
    return /^[0-9]{1,6}(\.[0-9]{1,2})?$/.test(n) && Number(n) > 0;
  }
  function estadoTexto(atual: string | null, pendente: string | null) {
    if (!ehRelay && !ehLocal) return 'sem dado do motor';
    if (atual) return `US$ ${atual}${pendente ? ` · validando US$ ${pendente}` : ''}`;
    if (pendente) return `validando US$ ${pendente}`;
    return 'sem valor, sem limite';
  }
  // o Salvar envia UM limite por vez (exclusividade); vazio nao envia.
  function alvoSalvar(): { kind: 'set_limite_diario' | 'set_limite_sessao'; valor: string } | null {
    if (sessaoInput.trim() !== '' && valorValido(sessaoInput)) return { kind: 'set_limite_sessao', valor: normalizar(sessaoInput) };
    if (diarioInput.trim() !== '' && valorValido(diarioInput)) return { kind: 'set_limite_diario', valor: normalizar(diarioInput) };
    return null;
  }
  function pedirSalvar() {
    const alvo = alvoSalvar();
    if (!alvo) return;
    if (realAtivo) { setConfirmando(alvo); return; }
    enviar(alvo.kind, alvo.valor);
  }
  function pedirDesligar(kind: 'set_limite_diario' | 'set_limite_sessao') {
    if (realAtivo) { setConfirmando({ kind, valor: '' }); return; }
    enviar(kind, '');
  }
  async function enviar(kind: 'set_limite_diario' | 'set_limite_sessao', valor: string) {
    setConfirmando(null);
    setOcupado(true); setMsg('');
    const chave = kind === 'set_limite_diario' ? 'limite_perda_diaria_usd' : 'limite_perda_sessao_usd';
    const rotulo = kind === 'set_limite_diario' ? 'diário' : 'da sessão';
    try {
      const r = ehRelay
        ? await fetch('/api/forex/relay/command', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind, payload: { [chave]: valor, origem: 'humano', [chave + '_origem']: 'humano', confirmacao_ts: Math.floor(Date.now() / 1000) } }) })
        : await fetch('/api/forex/limite', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind, valor, origem: 'humano' }) });
      const j = await r.json().catch(() => ({}));
      if (r.ok) {
        setMsg(valor === '' ? `Limite ${rotulo} desligado. O motor aplica em até 20 s.` : `Limite ${rotulo} de US$ ${valor} enviado ao motor. O motor valida e aplica em até 20 s.`);
        if (valor !== '') { if (kind === 'set_limite_diario') setDiarioInput(''); else setSessaoInput(''); }
      } else {
        setMsg('Falha ao enfileirar: ' + (j.detail || j.error || r.status));
      }
    } catch { setMsg('Sem conexão com a rota de limites.'); }
    finally { setOcupado(false); }
  }
  const alvo = alvoSalvar();
  const sessaoDesabilitada = diarioInput.trim() !== '';
  const diarioDesabilitado = sessaoInput.trim() !== '';
  return <>
    <div className="v7-cfg-sub"><h3>Limites de perda</h3><p>Limite da sessão e limite diário, manuais. Em DEMO muda direto; REAL segue só por clique humano.</p></div>
    <div className="v7-cfg-secao">
      <div className="v7-cfg-row">
        <div><h3>Limite de perda da sessão</h3><p>Estado atual: <b>{estadoTexto(sessaoAtual, sessaoPendente)}</b> — sem valor, sem limite.</p></div>
        <div className="v7-cfg-ctl">
          <input className="v7-cfg-input" value={sessaoInput} onChange={(e) => { setSessaoInput(e.target.value); if (e.target.value.trim() !== '') setDiarioInput(''); }} placeholder="US$ por sessão" inputMode="decimal" aria-label="Limite de perda da sessão em dólares" disabled={ocupado || (!ehRelay && !ehLocal) || sessaoDesabilitada} />
          {(sessaoAtual || sessaoPendente) && <button type="button" className="v7-conn-btn" disabled={ocupado || (!ehRelay && !ehLocal)} onClick={() => pedirDesligar('set_limite_sessao')}>{ocupado ? 'Enviando…' : 'Desligar'}</button>}
        </div>
      </div>
      <div className="v7-cfg-row">
        <div><h3>Limite de perda diário</h3><p>Estado atual: <b>{estadoTexto(diarioAtual, diarioPendente)}</b> — sem valor, sem limite.</p></div>
        <div className="v7-cfg-ctl">
          <input className="v7-cfg-input" value={diarioInput} onChange={(e) => { setDiarioInput(e.target.value); if (e.target.value.trim() !== '') setSessaoInput(''); }} placeholder="US$ por dia" inputMode="decimal" aria-label="Limite de perda diário em dólares" disabled={ocupado || (!ehRelay && !ehLocal) || diarioDesabilitado} />
          {(diarioAtual || diarioPendente) && <button type="button" className="v7-conn-btn" disabled={ocupado || (!ehRelay && !ehLocal)} onClick={() => pedirDesligar('set_limite_diario')}>{ocupado ? 'Enviando…' : 'Desligar'}</button>}
        </div>
      </div>
      <div className="v7-cfg-row">
        <div><h3>Salvar limite</h3><p>Sessão e diário são mutuamente exclusivos — só um pode estar ativo. Preencher um campo desabilita o outro. Para trocar de limite, desligue o atual e aguarde aplicar (até 20 s) antes de ligar o outro.</p></div>
        <div className="v7-cfg-ctl">
          <button type="button" className="v7-conn-btn" disabled={ocupado || (!ehRelay && !ehLocal) || !alvo} onClick={pedirSalvar}>{ocupado ? 'Enviando…' : 'Salvar'}</button>
        </div>
      </div>
      {!ehRelay && !ehLocal && <p>Sem conexão com o motor — os limites mudam pelo relay ou pela engrenagem local com o motor ligado.</p>}
      <p>Limite menor que a stake é só um aviso: a sessão continua e o painel/log mostram &apos;limite de perda menor que 1 entrada&apos; — não recusa a sessão.</p>
      {msg && <p>{msg}</p>}
      {confirmando && <div className="v7-cfg-secao" role="alertdialog" aria-modal="true" aria-label="Confirmar limite em REAL">
        <h3>Confirmar em REAL</h3>
        <p>{confirmando.valor === '' ? `Desligar o limite ${confirmando.kind === 'set_limite_diario' ? 'diário' : 'da sessão'}?` : `Definir o limite ${confirmando.kind === 'set_limite_diario' ? 'diário' : 'da sessão'} em US$ ${confirmando.valor}?`}</p>
        <p>Você está em REAL. Só o seu clique confirma — nenhum agente ou automação muda o limite.</p>
        <div className="v7-cfg-ctl">
          <button type="button" className="v7-conn-btn" disabled={ocupado} onClick={() => enviar(confirmando.kind, confirmando.valor)}>{ocupado ? 'Enviando…' : 'Confirmar'}</button>
          <button type="button" className="v7-conn-btn" disabled={ocupado} onClick={() => setConfirmando(null)}>Cancelar</button>
        </div>
      </div>}
    </div>
  </>;
}

// ui/painel-novo: recusas do REAL. STUB — ler_recusas le SO a conta
// DEMO (ultimos 7 dias); o agregador DEMO+REAL e bloqueador do
// instalador final.
export function RecusasRealSection() {
  return <>
    <div className="v7-cfg-sub"><h3>Recusas</h3><p>Por que o robô não entrou.</p></div>
    <div className="v7-cfg-secao">
      <p>Recusas DEMO (últimos 7 dias, /api/recusas) — aparecem como aviso no canto da tela:</p>
      <RecusasAviso />
      <p className="v7-stub">STUB (bloqueador REAL, obrigatório antes do instalador final): as recusas da conta REAL não têm endpoint — o painel não mostraria as recusas do REAL com o instalador liberado. Aguardando o agregador DEMO+REAL.</p>
    </div>
  </>;
}

// ui/painel-novo: flags do motor. A exposicao (item 16) tem interruptor
// local (preferencia, OFF por padrao); o canal de escrita no motor
// entra com o instalador. O resto e leitura apenas.
export function FlagsSection() {
  const [exposicao, setExposicao] = useState(false);
  const [expoMapa, setExpoMapa] = useState<Record<string, number> | null>(null);
  useEffect(() => {
    try {
      setExposicao(window.localStorage.getItem('odt_exposicao_moeda') === '1');
    } catch { /* ignore */ }
  }, []);
  function alternarExposicao() {
    const novo = !exposicao;
    setExposicao(novo);
    try { window.localStorage.setItem('odt_exposicao_moeda', novo ? '1' : '0'); } catch { /* ignore */ }
  }
  useEffect(() => {
    let disposed = false;
    async function refresh() {
      try {
        const r = await fetch('/api/forex/relay/status', { cache: 'no-store' });
        if (!r.ok) return;
        const sj = await r.json();
        const v = adaptRelayStatus(sj, [], 'frxEURUSD', Date.now() / 1000);
        if (!disposed && v) setExpoMapa(v.exposicao_moeda);
      } catch { /* sem dado do relay */ }
    }
    refresh();
    const id = setInterval(() => { if (!document.hidden) refresh(); }, 10000);
    return () => { disposed = true; clearInterval(id); };
  }, []);
  const expoChaves = expoMapa ? Object.keys(expoMapa).sort() : [];
  return <>
    <div className="v7-cfg-sub"><h3>Flags do motor</h3><p>Interruptores do instalador. A exposição grava a preferência local; o resto é leitura apenas.</p></div>
    <div className="v7-cfg-secao">
      <div className="v7-cfg-row">
        <div><h3>Exposição por moeda</h3><p>Item 16 (ODT_FLAG_EXPOSICAO_MOEDA) — recusa entrada quando a moeda já tem exposição no mesmo sentido. Desligado por padrão. Estado no repo: DESLIGADO.</p></div>
        <div className="v7-cfg-ctl">
          <span className="v7-conn-status">{exposicao ? '● Ligado' : '○ Desligado'}</span>
          <button type="button" className={'v7-switch' + (exposicao ? ' on' : '')} role="switch" aria-checked={exposicao} aria-label="Exposição por moeda" onClick={alternarExposicao} />
        </div>
      </div>
      <p className="v7-stub">STUB (item 16): o botão grava a preferência local; o canal de escrita no motor ainda não existe — a ligação entra com o instalador. Até lá, o motor segue a flag do repo (DESLIGADA).</p>
      <div className="v7-cfg-row">
        <div><h3>Exposição atual por moeda</h3><p>Ordens abertas DEMO (relay). Sem dado do relay, a tela mostra &apos;sem dados&apos; — nunca inventa número.</p></div>
        <div className="v7-cfg-ctl">
          {expoMapa === null
            ? <span className="v7-conn-status">sem dados</span>
            : expoChaves.length === 0
              ? <span className="v7-conn-status">sem exposição aberta</span>
              : <span className="v7-conn-status">{expoChaves.map((m) => `${m} ${expoMapa[m] > 0 ? '+' : ''}${expoMapa[m]}`).join(' · ')}</span>}
        </div>
      </div>
      <div className="v7-cfg-row"><div><h3>ODT_FLAG_STREAK_STAKE</h3><p>Item 15 — reduz a stake após 3 perdas seguidas (só fora de Forex). Estado no repo: DESLIGADO.</p></div><div className="v7-cfg-ctl"><span className="v7-conn-status">DESLIGADO</span></div></div>
      <p className="v7-stub">STUB: pendência obrigatória do instalador — as duas flags estão OFF no repo e não são ligadas no perfil do instalador. A tabela completa de 124 flags (33 no perfil) ainda será construída pelo Driver; ligar/desligar por aqui entra na fila do instalador.</p>
    </div>
  </>;
}

// ui/painel-novo: paineis anteriores — placar, historico, curva,
// desempenho, acerto direcional, o que aprendeu, backtest e noticias.
// Mesmo fetch/adapter do painel principal; so mudou de lugar.
export function PaineisAnterioresSection() {
  const [symbol, setSymbol] = useState('frxEURUSD');
  const [data, setData] = useState<any>(null);
  const [history, setHistory] = useState<any>(null);
  const [historyFonte, setHistoryFonte] = useState<'local' | 'relay'>('local');
  const [placarTotalRows, setPlacarTotalRows] = useState<Array<Record<string, unknown>>>([]);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const [btGrafico, setBtGrafico] = useState(false);
  const [btBusy, setBtBusy] = useState(false);
  const [btMsg, setBtMsg] = useState('');

  useEffect(() => {
    try {
      const salvo = window.localStorage.getItem('odt_par_exibicao');
      if (salvo && FOREX_PARES.includes(salvo as any)) setSymbol(salvo);
    } catch { /* ignore */ }
  }, []);
  useEffect(() => { const t = setInterval(() => setNowMs(Date.now()), 1000); return () => clearInterval(t); }, []);
  useEffect(() => {
    let disposed = false;
    async function refresh() {
      try {
        const [r1, r2] = await Promise.all([
          fetch('/api/forex/relay/status', { cache: 'no-store' }),
          fetch('/api/forex/relay/trades?limit=50', { cache: 'no-store' }),
        ]);
        if (!r1.ok || !r2.ok) return;
        const sj = await r1.json(); const tj = await r2.json();
        const v = adaptRelayStatus(sj, tj, symbol, Date.now() / 1000);
        if (!disposed && v && v.schema_version === 1 && v.agents.length === 11) setData(v);
      } catch { /* sem dado do relay */ }
    }
    refresh();
    const id = setInterval(() => { if (!document.hidden) refresh(); }, 10000);
    return () => { disposed = true; clearInterval(id); };
  }, [symbol]);
  useEffect(() => {
    let disposed = false;
    async function refresh() {
      try {
        const response = await fetch('/api/forex/history', { cache: 'no-store' });
        if (!response.ok) throw new Error('unavailable');
        const value = await response.json();
        if (value.schema_version !== 1 || value.conta !== 'DEMO' || value.restored !== true || value.live !== false || value.read_only !== true || !Array.isArray(value.operations) || !Array.isArray(value.pending)) throw new Error('invalid');
        if (!disposed) { setHistory(value); setHistoryFonte('local'); setPlacarTotalRows(value.operations as Array<Record<string, unknown>>); }
      } catch {
        try {
          const rr = await fetch('/api/forex/relay/trades?limit=50', { cache: 'no-store' });
          if (!rr.ok) throw new Error('unavailable');
          const rows = await rr.json();
          const value = adaptRelayTrades(rows, symbol);
          if (!value) throw new Error('invalid');
          if (!disposed) { setHistory(value); setHistoryFonte('relay'); setPlacarTotalRows(rows as Array<Record<string, unknown>>); }
        } catch { if (!disposed) setHistory(null); }
      }
    }
    refresh();
    const id = setInterval(() => { if (!document.hidden) refresh(); }, 10000);
    return () => { disposed = true; clearInterval(id); };
  }, [symbol]);

  async function rodarBacktest() {
    setBtBusy(true); setBtMsg('');
    try {
      const r = await fetch('/api/forex/relay/command', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind: 'backtest', payload: { grafico: btGrafico ? '1' : '0' } }) });
      setBtMsg(r.ok ? 'Backtest pedido. O progresso aparece abaixo.' : 'Não foi possível pedir o backtest agora.');
    } catch { setBtMsg('Não foi possível pedir o backtest agora.'); }
    finally { setBtBusy(false); }
  }

  const ehRelay = data?.source === 'relay';
  const observed = data?.status === 'observed';
  const agents: any[] = data?.agents || [];
  const voters = agents.filter((a: any) => a.role === 'vote');
  const call = voters.filter((a: any) => observed && a.status === 'observed' && a.direction === 'CALL').length;
  const put = voters.filter((a: any) => observed && a.status === 'observed' && a.direction === 'PUT').length;
  const missing = 8 - call - put;
  const saldo = ehRelay ? (observed && typeof data?.saldo_demo === 'number' ? data.saldo_demo : null) : null;
  const curveOps = (history?.operations || []).filter((r: any) => typeof r.profit === 'number' && typeof r.decided_at === 'number').map((r: any) => ({ decided_at: r.decided_at, profit: r.profit, result: r.result }));
  const placarPar = placarBreakeven(((history?.operations || []) as Array<Record<string, unknown>>).filter((r) => r.symbol === symbol));
  const placarTotal = placarBreakeven(placarTotalRows);
  const fumi = agents.find((a: any) => a.id === 'analyst_news');
  const fumiObs = observed && fumi?.status === 'observed';
  const tokeiObs = observed && data?.tokei.status === 'observed';
  const tokeiVolta = (() => { const u = (data?.tokei as any)?.until_epoch; if (!tokeiObs || !data?.tokei.block_new_entries || typeof u !== 'number') return null; const s = u - Math.floor(nowMs / 1000); return s > 0 ? `volta em ${Math.max(1, Math.ceil(s / 60))} min` : 'liberação iminente'; })();

  return <>
    <div className="v7-cfg-sub"><h3>Painéis anteriores</h3><p>Placar, histórico, curva, desempenho, aprendizado, backtest e notícias — o que antes ficava na tela principal.</p></div>
    <div className="v7-cfg-secao">
      <aside className="v7-score v7-glass"><h2>♧ PLACAR DOS AGENTES</h2><div className="v7-vote call"><span>● CALL</span><b>{call}<small>de 8 · entrada forçada</small></b></div><div className="v7-vote put"><span>● PUT</span><b>{put}<small>de 8 · entrada forçada</small></b></div><div className="v7-vote absent"><span>● Indisponíveis</span><b>{missing}<small>de 8</small></b></div>{data?.real_somente_leitura && <div className="v7-openop" role="status"><b>CONTA REAL · SOMENTE LEITURA</b><span>Liquidando contrato REAL aberto. Nenhuma compra nova na conta REAL sem clique. Volta sozinho para DEMO.</span></div>}<div className="v7-score-foot"><span>Confiança consolidada</span><b>{observed ? percentCfg(data?.atlas.confidence) : 'aguardando'}</b><small>Ajuste Atlas: {observed && data?.atlas.status === 'observed' ? `${((data.atlas.adjustment || 0) * 100).toFixed(1)} pp` : 'aguardando'} · não calibrado.<br />Tokei e Atlas não votam · Raiden é filtro.</small></div></aside>
      <aside className="v7-history v7-glass"><h2>◴ HISTÓRICO RESTAURADO</h2>{ehRelay && <small>Última operação: {data?.ultimo_buy?.contract_id || 'aguardando'}</small>}{history && (() => {
        const abRelay = ehRelay ? data?.contrato_aberto : null; const aberta = history.pending.filter((r: any) => r.symbol === symbol && typeof r.expiry_ms === 'number')[0];
        if (abRelay && typeof abRelay.contract_id === 'number') { const venc = typeof abRelay.vencimento === 'number' ? abRelay.vencimento * 1000 : null; return <div className="v7-openop"><b>OPERAÇÃO ABERTA · DEMO real (relay)</b><span>{String(abRelay.symbol || symbol).replace('frx', '')} · {abRelay.direction || 'Sem direção'} · contrato {abRelay.contract_id}{typeof abRelay.stake === 'number' ? ` · $${abRelay.stake.toFixed(2)}` : ''}{typeof abRelay.payout === 'number' ? ` · payout ${abRelay.payout.toFixed(2)}` : ''}</span><strong>{venc ? (venc > nowMs ? `expira em ${Math.floor((venc - nowMs) / 60000)}:${String(Math.floor(((venc - nowMs) % 60000) / 1000)).padStart(2, '0')}` : 'aguardando liquidação') : 'vencimento aguardando'}</strong></div>; }
        if (ehRelay) return <div className="v7-openop muted"><b>OPERAÇÃO ABERTA</b><span>{data?.contrato_aberto_informado ? 'Nenhuma pendente neste par.' : 'Sem dado do relay.'}</span></div>;
        return aberta ? <div className="v7-openop"><b>OPERAÇÃO ABERTA · hipotética local</b><span>{aberta.symbol.replace('frx', '')} · {aberta.direction || 'Sem direção'}</span><strong>{aberta.expiry_ms > nowMs ? `expira em ${Math.floor((aberta.expiry_ms - nowMs) / 60000)}:${String(Math.floor(((aberta.expiry_ms - nowMs) % 60000) / 1000)).padStart(2, '0')}` : 'aguardando liquidação local'}</strong></div> : <div className="v7-openop muted"><b>OPERAÇÃO ABERTA</b><span>Nenhuma pendente neste par.</span></div>;
      })()}{ehRelay && (() => { const ds = Array.isArray(data?.decisoes) ? data.decisoes : []; return <div className="v7-diario"><b>◷ DIÁRIO AO VIVO</b>{ds.length === 0 ? <small>aguardando publicação do motor (decisões e recusas)</small> : ds.slice(0, 4).map((d: any, i: number) => <span className="v7-diario-row" key={i}>{typeof d.ts === 'number' ? new Date(d.ts * 1000).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' }) : '--:--'} · {String(d.symbol || '--').replace('frx', '')} · {d.acao || 'sem ação'}{typeof d.quorum === 'number' ? ` · quorum ${d.quorum}/5${d.quorum_forcado ? ' forcado' : ''}` : ''}{d.motivo ? ` · ${d.motivo}` : ''}</span>)}</div>; })()}{history ? <><small>{historyFonte === 'relay' ? 'conta=DEMO · resultado real da corretora via relay' : 'conta=DEMO · hipotético · local'}<br />{historyFonte === 'relay' ? 'Votos e resultado do motor Windows.' : 'Não é resultado de contrato da corretora.'}</small><div className="v7-history-list">{history.pending.filter((r: any) => r.symbol === symbol).slice(0, 2).map((r: any, i: number) => <div className="v7-history-row" key={'pending' + i}><b>PENDENTE</b><span>{r.symbol.replace('frx', '')} · {r.direction || 'Sem direção'}</span></div>)}{history.operations.filter((r: any) => r.symbol === symbol).slice(0, 3).map((r: any) => <div className="v7-history-row" key={r.operation_id}><b>{historyFonte === 'relay' ? ({ win: 'WIN DEMO', loss: 'LOSS DEMO', neutral: 'NEUTRO', unavailable: 'INDISPONÍVEL' } as Record<string, string>)[r.result] || 'PENDENTE' : ({ win: 'WIN HIPOTÉTICO', loss: 'LOSS HIPOTÉTICO', neutral: 'NEUTRO', unavailable: 'INDISPONÍVEL' } as Record<string, string>)[r.result] || 'PENDENTE'}</b><span>{r.symbol.replace('frx', '')} · {r.direction}{typeof r.stake === 'number' ? ` · $${r.stake.toFixed(2)}` : ''}{typeof r.payout === 'number' ? ` · payout ${r.payout.toFixed(2)}` : ''} · {typeof r.profit === 'number' ? r.profit.toFixed(2) + ' USD' : 'Lucro indisponível'}</span></div>)}{!history.pending.some((r: any) => r.symbol === symbol) && !history.operations.some((r: any) => r.symbol === symbol) && <p>Sem registros deste par.</p>}</div><small>{history.pending_count} pendentes · {history.settlement_event_count} eventos{history.truncated ? ' · amostra limitada' : ''}<br />{historyFonte === 'relay' ? 'Fila Supabase do motor · heartbeat 15s' : 'Restaurado do SQLite · não ao vivo'}</small>{historyFonte === 'local' && <small className="v7-pnl">{(() => { const hoje = new Date(); hoje.setHours(0, 0, 0, 0); const ms = hoje.getTime(); const ops = history.operations.filter((r: any) => typeof r.profit === 'number' && typeof r.decided_at === 'number' && r.decided_at * 1000 >= ms); const soma = ops.reduce((a: number, r: any) => a + r.profit, 0); return `Resultado hipotético do dia: ${soma >= 0 ? '+' : ''}${soma.toFixed(2)} USD · parada automática não exposta nesta API`; })()}</small>}{historyFonte === 'relay' && <small className="v7-pnl">Lucro real da corretora quando publicado pelo motor; ausente = indisponível, nunca estimado.</small>}</> : <><div className="v7-history-empty"><span>◷</span><b>Histórico indisponível</b><p>Fonte local não configurada ou sem conexão. Nenhum resultado é inventado.</p></div><small>Configure a pasta dedicada do host.<br />Não usa votos para inferir WIN/LOSS.</small></>}</aside>
      <BalanceCurve ops={curveOps} saldoAtual={saldo} />
      <div className="v7-lat-dir">{ehRelay && data?.desempenho ? (() => { const d: any = data.desempenho; const pct = (x: unknown) => typeof x === 'number' ? `${(100 * x).toFixed(1)}%` : '-'; const be = d.curva?.breakeven; const pts: number[] = Array.isArray(d.curva?.pontos) ? d.curva.pontos : []; const pr = d.placar_real || {}; return <article className="v7-desempenho v7-glass"><h2>▲ DESEMPENHO</h2><p><small>Por conta (DEMO e REAL separados; legado fora do critério): </small>{Object.entries(d.por_conta || {}).map(([c, v]: [string, any]) => <span className="v7-motivo" key={c}>{c} · N={v?.n ?? 0} · acerto {pct(v?.acerto)} </span>)}</p><p><small>Curva de aprendizado (janela de {d.curva?.janela} ops; break-even {pct(be)}): </small>{pts.length > 0 ? <svg width="240" height="48" role="img" aria-label="curva de aprendizado"><polyline fill="none" stroke="currentColor" strokeWidth="1.5" points={pts.map((v, i) => `${(i * 240 / Math.max(pts.length - 1, 1)).toFixed(1)},${(48 - 48 * Math.min(Math.max(v, 0), 1)).toFixed(1)}`).join(' ')} />{typeof be === 'number' ? <line x1="0" x2="240" y1={48 - 48 * be} y2={48 - 48 * be} stroke="currentColor" strokeDasharray="3 3" /> : null}</svg> : <span className="v7-motivo">ainda sem {d.curva?.janela} operações liquidadas</span>}</p><p><small>Calibração (confiança prevista x acerto real): </small>{(d.calibracao || []).map((b: any, i: number) => <span className="v7-motivo" key={i}>{b.faixa?.[0]?.toFixed?.(1)}-{b.faixa?.[1]?.toFixed?.(1)} · N={b.n} · prevista {pct(b.conf_media)} · real {pct(b.acerto)}{isFaixaAmostraInsuficiente(b) ? ' · amostra insuficiente' : ''} </span>)}</p><p><small>Critério do REAL: </small><span className="v7-motivo">{pr.ops ?? 0}/{pr.meta ?? 200} operações da versão final</span><span className="v7-motivo">lucro {pr.lucro_positivo ? 'sim' : 'não'}</span><span className="v7-motivo">{pr.pares_acima ?? 0}/{pr.pares_total ?? 25} pares acima do break-even</span></p>{d.alerta_queda?.alerta ? <p role="alert"><strong>ATENÇÃO: acerto da janela abaixo do break-even por 3 dias seguidos.</strong> <small>Só aviso, nada é bloqueado.</small></p> : null}</article>; })() : null}{ehRelay && data?.acerto_direcional ? (() => { const a: any = data.acerto_direcional; const t: any = a.total || {}; const pct = (x: unknown) => typeof x === 'number' ? `${(100 * x).toFixed(1)}%` : '-'; const ic = Array.isArray(t.wilson95) ? t.wilson95 : null; return <article className="v7-acerto v7-glass"><h2>◎ ACERTO DIRECIONAL (sinais do painel)</h2><p><small>Sinais avaliados: </small>{t.sinais ?? 0}<small> · com vela: </small>{t.n ?? 0}<small> · acertos: </small>{t.acertos ?? 0}<small> · taxa: </small>{pct(t.taxa)}{ic && typeof ic[0] == 'number' && typeof ic[1] == 'number' ? <small> · IC95 {pct(ic[0])}-{pct(ic[1])}</small> : null}{typeof t.sem_candle === 'number' && t.sem_candle > 0 ? <small> · sem vela: {t.sem_candle}</small> : null}</p><small>{a.aviso}</small></article>; })() : null}{ehRelay && data?.aprendizado ? <article className="v7-aprendizado v7-glass"><h2>✦ O QUE APRENDEU</h2>{data.aprendizado.features ? <p><small>Pesos por indicador (Kairo): </small>{Object.entries(data.aprendizado.features).map(([k, v]: [string, unknown]) => <span className="v7-motivo" key={k}>{k} {Number(v).toFixed(2)} </span>)}</p> : null}{data.aprendizado.priors_base ? <p><small>Base histórica M15 · hora atual: </small>{Object.entries(data.aprendizado.priors_base).map(([par, m]: [string, unknown]) => <span className="v7-motivo" key={par}>{String(par).replace('frx', '')} · {Object.entries(m as Record<string, number>).map(([k, v]) => `${k} ${(100 * Number(v)).toFixed(0)}%`).join(', ')} </span>)}</p> : null}{data.aprendizado.vol_fatores ? <p><small>Calibração de volatilidade (reduz o score do par no ranking): </small>{Object.entries(data.aprendizado.vol_fatores).map(([par, v]: [string, unknown]) => <span className="v7-motivo" key={par}>{String(par).replace('frx', '')} ×{Number(v).toFixed(2)} </span>)}</p> : null}{data.aprendizado.anti_overfit ? <p><small>Anti-overfit (encolhe o peso para 1.0 quando o recente diverge do histórico): </small>{(data.aprendizado.anti_overfit.encolhidos || []).length === 0 ? <span className="v7-motivo">não agiu em nenhum peso</span> : (data.aprendizado.anti_overfit.encolhidos || []).map((e: any) => <span className="v7-motivo" key={e.feature}>{String(e.feature)} {Number(e.w_antes).toFixed(2)}→{Number(e.w_depois).toFixed(2)} (z {Number(e.z).toFixed(1)}) </span>)}</p> : null}<small>Taxa histórica não é garantia. Pesos começam neutros e só mudam com operações reais.</small></article> : null}{ehRelay && data?.latencia ? (() => { const l: any = data.latencia; const seg = (x: unknown) => typeof x === 'number' ? `${x.toFixed(2).replace('.', ',')} s` : '-'; const preco = (x: unknown) => typeof x === 'number' ? x.toFixed(5).replace('.', ',') : '-'; const linha = (rotulo: string, e: any, fmt: (x: unknown) => string) => e ? <p><small>{rotulo} · N={e.n} · p50 {fmt(e.p50)} · p95 {fmt(e.p95)} · média {fmt(e.media)}</small></p> : <p><small>{rotulo} · sem dado</small></p>; const t: any = l.total; return <article className="v7-latencia v7-glass"><h2>◷ LATÊNCIA DO CAMINHO DE COMPRA</h2><p><small>Janela de {l.janela_ops} operação(ões) DEMO · sinal → preenchimento.{l.janela_ops === 0 ? ' Ainda sem operações liquidadas.' : ''}</small></p>{linha('Borda → intenção', l.por_etapa?.borda_intencao_s, seg)}{linha('Intenção → preenchimento', l.por_etapa?.intencao_preenchimento_s, seg)}{linha('Slippage de preço', l.por_etapa?.slippage_preco, preco)}{t ? <p><strong>Total:</strong> <small>N={t.n} · p50 {seg(t.p50)} · p95 {seg(t.p95)} · média {seg(t.media)}</small></p> : <p><small>Total · sem dado</small></p>}{l.alerta === true ? <p role="alert"><strong>ATENÇÃO: p95 total acima de {seg(l.alerta_p95_total_s)}.</strong> <small>Só aviso, nada é bloqueado.</small></p> : l.alerta === false ? <p><small>p95 total dentro do limite ({seg(l.alerta_p95_total_s)}).</small></p> : <p><small>Alerta de p95 total sem dado.</small></p>}<small>Borda → intenção tem precisão de ~1 s (p50 abaixo de 1 s é impreciso, não é fracasso). Nunca entra no aprendizado.</small></article>; })() : null}{ehRelay && data?.calibracao_estabilidade ? (() => { const c: any = data.calibracao_estabilidade; const pct = (x: unknown) => typeof x === 'number' ? `${(100 * x).toFixed(1).replace('.', ',')}%` : '-'; return <article className="v7-calibracao v7-glass"><h2>✓ CALIBRAÇÃO · ESTABILIDADE</h2><p><small>Veredito (item 12): </small><strong>{c.estavel ? 'ESTÁVEL' : 'INSTÁVEL'}</strong><small> · N={c.n} operações DEMO liquidadas</small></p><p><small>Desvio split-half: </small>{c.desvio_split_half === null ? <small>não aplicável (amostra menor que 200)</small> : <small>{pct(c.desvio_split_half)}</small>}<small> · Desvio medidor: </small>{c.desvio_medidor === null ? <small>sem faixa qualificada</small> : <small>{pct(c.desvio_medidor)}</small>}<small> · tolerância 10,0%</small></p><small>Telemetria (regra 20 — sombra): não muda decisão, stake ou gate. Estável = desvio do medidor e do split-half dentro de 10,0%.</small></article>; })() : null}{ehRelay && data?.saude_fontes ? (() => { const s: any = data.saude_fontes; const entradas = Object.entries(s); const conta = (e: string) => entradas.filter(([, v]: [string, any]) => v?.estado === e).length; const idade = (x: unknown) => typeof x === 'number' ? `${Math.round(x)} s` : '-'; const hora = (x: unknown) => typeof x === 'number' ? new Date(x * 1000).toLocaleTimeString('pt-BR') : '-'; return <article className="v7-saude-fontes v7-glass"><h2>✚ SAÚDE DAS FONTES</h2><p><small>OK {conta('OK')} · ATENÇÃO {conta('ATENCAO')} · FALHA {conta('FALHA')} · sem registro {conta('SEM_REGISTRO')}</small></p>{entradas.map(([f, v]: [string, any]) => <p key={f}><small>{f} · {v?.estado ?? '-'} · idade {idade(v?.idade_s)} · último OK {hora(v?.ultimo_ok)}{v?.erro ? ` · ${v.erro}` : ''}</small></p>)}<small>Só leitura, nunca bloqueia entrada. Ausência de registro nunca vira viva nem caída.</small></article>; })() : null}{ehRelay && (data?.cerebro_versao || data?.cerebro_prova || data?.cerebro_troca) ? (() => { const cv: any = data.cerebro_versao; const cp: any = data.cerebro_prova; const ct: any = data.cerebro_troca; const dataBR = (x: unknown) => typeof x === 'number' ? new Date(x * 1000).toLocaleString('pt-BR', { timeZone: 'America/Sao_Paulo' }) : '-'; const pct = (x: unknown) => typeof x === 'number' ? `${(100 * x).toFixed(1).replace('.', ',')}%` : '-'; const ret = (x: unknown) => typeof x === 'number' ? `${x >= 0 ? '+' : ''}${x.toFixed(3).replace('.', ',')}` : 'sem dado'; const braco = (rotulo: string, b: any) => b ? <p><small>{rotulo} {b.versao} · N={b.n} · retorno líquido por stake {ret(b.retorno_liquido_por_stake)} · acurácia (informativa) {b.acuracia === null ? 'sem dado' : pct(b.acuracia)}</small></p> : null; const statusProva = { melhor: 'MELHOR', pior: 'PIOR', empate: 'EMPATE', amostra_insuficiente: 'AMOSTRA INSUFICIENTE' } as Record<string, string>; const statusTroca = { trocou: 'TROCOU', sem_troca: 'SEM TROCA', rollback: 'ROLLBACK', sem_dados: 'SEM DADOS' } as Record<string, string>; return <article className="v7-ciclo-noturno v7-glass"><h2>◐ CICLO NOTURNO · CÉREBRO</h2>{cv ? <p><small>Versão ativa: </small><strong>{cv.id}</strong><small> · treinado {dataBR(cv.treinado_desde)} → {dataBR(cv.treinado_ate)} · dados até {dataBR(cv.dados_ate)} (Brasília)</small></p> : <p><small>Versão ativa: sem versão ativa publicada</small></p>}{cp ? <><p><small>Última prova walk-forward: </small><strong>{statusProva[cp.status] ?? cp.status}</strong><small> · {dataBR(cp.data)} · cobertura {pct(cp.cobertura)} · estabilidade {cp.estabilidade === null ? 'sem dado' : cp.estabilidade.toFixed(3).replace('.', ',')}</small></p>{braco('Nova:', cp.nova)}{braco('Atual:', cp.atual)}<small>A troca decide só pelo retorno líquido por stake; acurácia é só informativa.</small></> : <p><small>Última prova: nunca houve prova publicada</small></p>}{ct ? <p><small>Última troca: </small><strong>{statusTroca[ct.status] ?? ct.status}</strong>{ct.ultima_troca ? <small> · última troca {ct.ultima_troca.versao} em {dataBR(ct.ultima_troca.data)}</small> : ct.status === 'sem_dados' ? <small> · sem dados</small> : <small> · sem troca histórica</small>}</p> : null}<small>Ciclo noturno DEMO (sombra): só leitura, nunca muda decisão, stake ou gate.</small></article>; })() : null}{ehRelay && data?.licoes ? (() => { const ls: any = data.licoes; const dataBR = (x: unknown) => typeof x === 'number' ? new Date(x * 1000).toLocaleString('pt-BR', { timeZone: 'America/Sao_Paulo' }) : '-'; return <article className="v7-ciclo-noturno-licoes v7-glass"><h2>◐ LIÇÕES DO CICLO NOTURNO</h2>{ls.map((l: any, i: number) => <p key={i}><small>{l.agente} · {dataBR(l.data)}: {l.texto}</small></p>)}<small>Reflexão DEMO (sombra): só leitura, nunca muda decisão, stake ou gate. Sem lições publicadas, a seção some.</small></article>; })() : null}</div>
      <div className="v7-lat-esq">{ehRelay ? (() => { const b: any = data?.backtest; const pct = (x: unknown) => typeof x === 'number' ? `${(100 * x).toFixed(1)}%` : '-'; const rodando = b?.estado === 'rodando'; const r: any = b?.estado === 'ok' ? b.resultado : null; const linhas = (o: any) => Object.entries(o || {}).map(([k, v]: [string, any]) => <tr key={k}><td>{String(k).replace('frx', '')}</td><td>{v?.n ?? 0}</td><td>{pct(v?.acerto)}</td><td>{pct(v?.breakeven)}</td><td>{typeof v?.pnl === 'number' ? v.pnl.toFixed(2) : '-'}</td><td>{v?.acima === null || v?.acima === undefined ? '-' : v.acima ? 'acima' : 'abaixo'}</td></tr>); const tab = (titulo: string, o: any) => <table className="v7-bt-tabela"><caption>{titulo}</caption><thead><tr><th>chave</th><th>N</th><th>acerto</th><th>break-even</th><th>P&amp;L (US$)</th><th></th></tr></thead><tbody>{linhas(o)}</tbody></table>; return <article className="v7-backtest v7-glass"><h2>⟲ BACKTEST (M15, somente leitura)</h2><p><label><input type="checkbox" checked={btGrafico} onChange={(e) => setBtGrafico(e.target.checked)} disabled={btBusy || rodando} /> Incluir estudo de gráfico (mais lento)</label> <button type="button" onClick={rodarBacktest} disabled={btBusy || rodando}>Rodar backtest</button> {btMsg ? <small>{btMsg}</small> : null}</p>{rodando ? <p role="status"><small>{b.fase === 'coleta' ? 'Baixando velas M15 (leitura pública)…' : `Simulando ${b.feito ?? 0}/${b.total ?? 25}${b.par ? ` · ${String(b.par).replace('frx', '')}` : ''}`}</small><progress max={b.total ?? 25} value={b.feito ?? 0} /></p> : null}{b?.estado === 'erro' ? <p role="alert"><small>O backtest falhou ({String(b.erro || 'erro')}). Tente de novo.</small></p> : null}{r ? <div><p><strong>Total:</strong> N={r.total?.n} · acerto {pct(r.total?.acerto)} · break-even {pct(r.total?.breakeven)} · P&amp;L US$ {typeof r.total?.pnl === 'number' ? r.total.pnl.toFixed(2) : '-'}</p>{tab('Por par', r.par)}{tab('Por hora (BRT)', r.hora)}{tab('Por direção', r.direcao)}{Array.isArray(r.payout_padrao) && r.payout_padrao.length > 0 ? <p role="alert"><small>AVISO: payout {String(r.payout_padrao_valor)} usado só como último recurso em {r.payout_padrao.map((s: string) => s.replace('frx', '')).join(', ')} (sem payout do seletor nem registrado).</small></p> : null}{Array.isArray(r.coleta_falhou) && r.coleta_falhou.length > 0 ? <p><small>Sem velas: {r.coleta_falhou.map((s: string) => s.replace('frx', '')).join(', ')}.</small></p> : null}<small>{r.aviso} Gráfico: {r.grafico ? 'ligado' : 'desligado'}. Nunca entra no aprendizado.</small></div> : null}</article>; })() : null}</div>
      <article className="v7-noticias v7-glass"><h2>◉ NOTÍCIAS · FUMI + CALENDÁRIO</h2><strong className={fumiObs ? 'positive' : 'warning'}>{fumiObs ? `Fumi: ${fumi.direction || 'sem direção'} · ${percentCfg(fumi.confidence)}` : 'aguardando dados'}</strong><p>Calendário (Tokei): {tokeiObs ? (data?.tokei.block_new_entries ? 'BLOQUEADO' : 'LIVRE NA OBSERVAÇÃO') : 'aguardando leitura'}{tokeiObs ? ` · ${reasonsCfg[data?.tokei.reason_code || ''] || 'Sem leitura de calendário/mercado'}` : ''}{tokeiVolta ? ` · ${tokeiVolta}` : ''}</p><small>Notícias de alto impacto travam entradas 15 min antes e 30 min depois.<br />Os títulos entram na decisão do agente.</small></article>
      <p>Breakeven do par: {placarPar.winrate !== null && placarPar.breakeven !== null ? `acerto ${(100 * placarPar.winrate).toFixed(1)}% · alvo ${(100 * placarPar.breakeven).toFixed(1)}%` : 'sem dado'} · Breakeven total: {placarTotal.winrate !== null && placarTotal.breakeven !== null ? `acerto ${(100 * placarTotal.winrate).toFixed(1)}% · alvo ${(100 * placarTotal.breakeven).toFixed(1)}%` : 'sem dado'}</p>
    </div>
  </>;
}

// item 2 (recortes par/hora/direcao/agente, #253): leitura do relatorio
// que o relay ja publica dentro de acerto_direcional (cache de 60 s);
// sem recortes, a secao some (nunca inventa numero). Hora em UTC;
// win = profit > 0; soma por agente != total (um sinal pode ter varios
// aprovadores e o paper nao tem atribuicao por agente). Mesmo
// fetch/adapter do painel principal; sem endpoint novo.
export function RecortesSection() {
  const [recortes, setRecortes] = useState<RecortesRelatorio | null>(null);
  const [aviso, setAviso] = useState('');
  useEffect(() => {
    let disposed = false;
    async function refresh() {
      try {
        const r = await fetch('/api/forex/relay/status', { cache: 'no-store' });
        if (!r.ok) return;
        const sj = await r.json();
        const v = adaptRelayStatus(sj, [], 'frxEURUSD', Date.now() / 1000);
        if (!disposed && v) {
          setRecortes(v.acerto_direcional?.recortes ?? null);
          setAviso(typeof v.acerto_direcional?.aviso === 'string' ? v.acerto_direcional.aviso : '');
        }
      } catch { /* sem dado do relay */ }
    }
    refresh();
    const id = setInterval(() => { if (!document.hidden) refresh(); }, 10000);
    return () => { disposed = true; clearInterval(id); };
  }, []);
  if (!recortes) return null;
  const resumo = recortes.resumo;
  const usd = (v: number) => `${v >= 0 ? '+' : ''}${v.toFixed(2)}`;
  const tabela = (titulo: string, coluna: string, linhas: Array<[string, RecorteBalde]>, rotulo: (k: string) => string) => (
    <div>
      <p><small>{titulo}</small></p>
      {linhas.length === 0
        ? <p><small>sem dados</small></p>
        : <table>
            <thead><tr><th>{coluna}</th><th>n</th><th>wins</th><th>losses</th><th>acerto</th><th>EV (US$)</th></tr></thead>
            <tbody>{linhas.map(([k, b]) => <tr key={k}><td>{rotulo(k)}</td><td>{b.n}</td><td>{b.wins}</td><td>{b.losses}</td><td>{percentCfg(b.win_rate)}</td><td>{usd(b.ev)}</td></tr>)}</tbody>
          </table>}
    </div>
  );
  const rotuloChavePar = (k: string) => (FOREX_PARES.includes(k as any) ? rotuloPar(k) : k);
  return <>
    <div className="v7-cfg-sub"><h3>Recortes de acerto (item 2)</h3><p>Acerto por par, hora (UTC), direção e agente — operações liquidadas.</p></div>
    <div className="v7-cfg-secao">
      <article className="v7-recortes v7-glass">
        <h2>◈ RECORTES DE ACERTO</h2>
        <p><small>Operações liquidadas: </small>{resumo.operacoes}<small> · wins: </small>{resumo.wins}<small> · losses: </small>{resumo.losses}<small> · acerto: </small>{percentCfg(resumo.win_rate)}<small> · EV: US$ </small>{usd(resumo.ev)}<small> · P&amp;L: US$ </small>{usd(resumo.profit_total)}</p>
        {resumo.origens ? <p><small>{Object.entries(resumo.origens).map(([k, v]) => `${k}=${v}`).join(' · ')}{typeof resumo.ignoradas === 'number' ? ` · ignoradas=${resumo.ignoradas}` : ''}{typeof resumo.sem_agente === 'number' ? ` · sem agente=${resumo.sem_agente}` : ''}</small></p> : null}
        {tabela('Por par', 'Par', Object.entries(recortes.por_par), rotuloChavePar)}
        {tabela('Por hora (UTC)', 'Hora', Object.entries(recortes.por_hora), (k) => `${k}h`)}
        {tabela('Por direção', 'Direção', Object.entries(recortes.por_direcao), (k) => k)}
        {tabela('Por agente', 'Agente', Object.entries(recortes.por_agente), (k) => k)}
        {recortes.notas.map((n, i) => <p key={i}><small>{n}</small></p>)}
        {aviso ? <p><small>{aviso}</small></p> : null}
      </article>
    </div>
  </>;
}

// ui/painel-novo (restaura v7-pets + rodape do grafico): Agentes e
// status do motor — as 3 funcoes que sumiram no reskin e nao estavam
// em nenhuma secao da engrenagem. (1) Por agente: motivo
// (reason_code, coluna ADITIVA 'agentes_motivos' do relay) e 'peso X'
// (agentes_pesos), com a arte do gato ou o placeholder ARTE PENDENTE
// da fileira antiga. (2) Status do token da conta
// (conta_demo_autenticada): ' · token ok' / ' · token sem
// confirmação'. (3) Rodape do grafico: 'Ordens DEMO executadas pelo
// motor' / 'Sem envio de ordens' + status do robo (v7-status-robo,
// mesma regra do painel antigo). Mesmo fetch/adapter do painel
// principal; sem endpoint novo. Sem dado do relay = 'aguardando
// dados do relay', nunca inventado.
const artCfg: Record<string, string> = { Hikari: 'hikari', Yami: 'yami', Kairo: 'kairo', Raiden: 'raiden', Fumi: 'fumi', Tokei: 'tokei', Azathoth: 'azathoth', Atlas: 'atlas', Fogueira: 'fogueira', Hibana: 'hibana', Mamoru: 'mamoru' };
const ROTULO_CURTO_CFG: Record<string, string> = { Hikari: 'Favor', Kairo: 'Análise técnica', Fogueira: 'Síntese', Fumi: 'Notícias', Hibana: 'Debate', Mamoru: 'Defesa', Raiden: 'Volatilidade', Tokei: 'Timing', Azathoth: 'Monte Carlo', Atlas: 'Contexto', Yami: 'Contra' };

export function AgentesStatusSection() {
  const [symbol, setSymbol] = useState('frxEURUSD');
  const [data, setData] = useState<any>(null);
  useEffect(() => {
    try {
      const salvo = window.localStorage.getItem('odt_par_exibicao');
      if (salvo && FOREX_PARES.includes(salvo as any)) setSymbol(salvo);
    } catch { /* ignore */ }
  }, []);
  useEffect(() => {
    let disposed = false;
    async function refresh() {
      try {
        const [r1, r2] = await Promise.all([
          fetch('/api/forex/relay/status', { cache: 'no-store' }),
          fetch('/api/forex/relay/trades?limit=50', { cache: 'no-store' }),
        ]);
        if (!r1.ok || !r2.ok) return;
        const sj = await r1.json(); const tj = await r2.json();
        const v = adaptRelayStatus(sj, tj, symbol, Date.now() / 1000);
        if (!disposed && v && v.schema_version === 1 && v.agents.length === 11) setData(v);
      } catch { /* sem dado do relay */ }
    }
    refresh();
    const id = setInterval(() => { if (!document.hidden) refresh(); }, 10000);
    return () => { disposed = true; clearInterval(id); };
  }, [symbol]);

  const ehRelay = data?.source === 'relay';
  const observed = data?.status === 'observed';
  const agents: any[] = data?.agents || [];
  const estadoRobo = ehRelay ? (data?.estado_robo ?? null) : null;
  // mesma regra do painel antigo (v7-status-robo): operando/pausado/
  // halt pelo estado; sem estado, relay = aguardando dados.
  const roboRotulo = estadoRobo === 'operando' ? 'OPERANDO' : estadoRobo === 'pausado' ? 'PAUSADO' : estadoRobo === 'halt' ? 'HALT' : ehRelay ? 'AGUARDANDO DADOS' : null;
  const tokenTxt = ehRelay && observed
    ? (data?.conta_demo_autenticada === true ? ' · token ok' : data?.conta_demo_autenticada === false ? ' · token sem confirmação' : '')
    : '';
  const votoTxt = (a: any) => {
    if (a.role === 'gate') return 'Gate';
    if (a.role === 'confidence_modifier') return 'Ajuste';
    if (a.role === 'filter') return observed && a.status === 'observed' ? 'Filtro' : 'Filtro · aguardando';
    if (!observed || a.status !== 'observed') return 'Indisponível';
    return a.direction ? `${a.direction} · ${percentCfg(a.confidence)}` : percentCfg(a.confidence);
  };

  return <>
    <div className="v7-cfg-sub"><h3>Agentes e status do motor</h3><p>Motivo e peso por agente, token da conta e o rodapé do gráfico — o que antes ficava na fileira de gatos e no gráfico da tela principal.</p></div>
    <div className="v7-cfg-secao">
      <div className="v7-cfg-row">
        <div><h3>Agentes</h3><p>Nome, voto, confiança, motivo (reason_code) e peso — a fileira v7-pets do painel antigo.</p></div>
      </div>
      {!data
        ? <p>aguardando dados do relay</p>
        : <div className="v7-pets v7-pets-row">{agents.map((agent: any) => (
          <article key={agent.id} className="v7-pet">
            <div className={'v7-bubble ' + (agent.status === 'observed' && observed ? 'available' : '')}>{votoTxt(agent)}</div>
            {artCfg[agent.name] ? <img src={`/v7/cats/${artCfg[agent.name]}.png`} alt={`Gato ${agent.name}`} /> : <div className="v7-cat-placeholder" role="img" aria-label={`Arte de ${agent.name} em aprovação`}>♧<small>ARTE PENDENTE</small></div>}
            <b>{agent.name}</b><small>{ROTULO_CURTO_CFG[agent.name] || agent.role}</small>
            {observed && agent.reason_code ? <small className="v7-motivo">{agent.reason_code}</small> : null}
            {agent.peso != null ? <small className="v7-motivo">peso {agent.peso}</small> : null}
          </article>))}
        </div>}
      <div className="v7-cfg-row">
        <div><h3>Conta</h3><p>Token da conta DEMO — confirmação da autenticação no relay.</p></div>
        <div className="v7-cfg-ctl"><span className="v7-conn-status" role="status">{!data ? 'aguardando dados do relay' : (tokenTxt || 'token sem dado do relay')}</span></div>
      </div>
      <div className="v7-cfg-row">
        <div><h3>Status do robô</h3><p>Rodapé do gráfico do painel antigo: envio de ordens e estado do robô.</p></div>
        <div className="v7-cfg-ctl">
          <span>{!data ? 'aguardando dados do relay' : (ehRelay ? 'Ordens DEMO executadas pelo motor' : 'Sem envio de ordens')}</span>
          <span className="v7-status-robo">{!data ? 'AGUARDANDO DADOS' : (ehRelay ? (roboRotulo || 'AGUARDANDO DADOS') : 'BLOQUEADO')}</span>
        </div>
      </div>
    </div>
  </>;
}

// ui/painel-novo: diagnostico — avisos, mercado e erros, antes na
// tela principal. Os avisos (backup/host/recusas) sao pílulas fixas
// no canto, mesmos componentes; mercado e erros entram no fluxo.
export function DiagnosticoSection() {
  return <>
    <div className="v7-cfg-sub"><h3>Diagnóstico</h3><p>Avisos, mercado e erros — o que antes ficava na tela principal.</p></div>
    <div className="v7-cfg-secao">
      <p>Backup, acesso ao host e recusas DEMO aparecem como avisos no canto da tela (mesmos componentes da tela principal).</p>
      <BackupAviso />
      <SaudeAviso />
      <div className="v7-diag-grid"><MarketCards /></div>
      <ErrosAba />
      <RaioXAba />
    </div>
  </>;
}

// assistente (sugestao registrada 09/12, PR #276): parse invalido por
// provedor/modelo na cadeia de noticias (analyst_news). Mesma fonte da
// aba Erros (/api/forex/relay/erros <- odt_erros, drenado do
// invalid-responses.jsonl pelo relay). Cada linha conta 1 resposta
// invalida de 1 provedor/modelo — o total NAO e o n de votos
// invalid_parse (a cadeia tenta a rota seguinte antes de desistir).
// Some quando nao ha nenhuma linha da cadeia; sem dado, mostra
// indisponivel em vez de inventar zero.
export function InvalidParseSection() {
  const [grupos, setGrupos] = useState<InvalidParseContagem[] | null>(null);
  useEffect(() => {
    let morto = false;
    async function carrega() {
      try {
        const r = await fetch('/api/forex/relay/erros?limit=200', { cache: 'no-store' });
        if (!r.ok) throw new Error('unavailable');
        const rows = await r.json();
        if (!morto) setGrupos(agregaInvalidParse(rows));
      } catch {
        if (!morto) setGrupos(null);
      }
    }
    carrega();
    const t = setInterval(() => { if (!document.hidden) carrega(); }, 30000);
    return () => { morto = true; clearInterval(t); };
  }, []);
  if (grupos !== null && grupos.length === 0) return null;
  const total = (grupos || []).reduce((s, g) => s + g.contagem, 0);
  return <>
    <div className="v7-cfg-sub"><h3>Parse inválido por provedor/modelo</h3><p>Respostas inválidas da cadeia de notícias (analyst_news) por provedor/modelo — qual chave erra mais, para reordenar a cadeia por confiabilidade medida.</p></div>
    <div className="v7-cfg-secao">
      {grupos === null
        ? <p>fonte de erros indisponível neste painel</p>
        : <div className="v7-erros-painel">
            <table><thead><tr><th>Provedor/modelo</th><th>Qtd</th><th>Último</th></tr></thead>
              <tbody>{grupos.map((g) => (
                <tr key={g.modelo}>
                  <td>{g.modelo}</td><td>{g.contagem}</td>
                  <td>{g.ultimo_ts === null ? '-' : new Date(g.ultimo_ts * 1000).toLocaleString('pt-BR')}</td>
                </tr>))}</tbody></table>
            <p>{total} resposta(s) inválida(s) no período. Cadeia: groq gpt-oss-20b → gpt-oss-120b → gemini-3.5-flash-lite → openrouter lightning.</p>
          </div>}
    </div>
  </>;
}

// ui/painel-novo: diagnosticos legados (abas + SOMBRA/DEMO), movidos
// da tela principal (home-client) para a engrenagem. Mesmo fetch
// (/api/painel/*) e mesmos botoes; nada mudou no comportamento.
const legadoPages = ['Hoje', 'Operação ao vivo', 'Placar dos agentes', 'Curva de resultado', 'Limites e disciplina'];
const legadoShadowPages = ['Estrutura', 'Confiança', 'Validação'];
const legadoApi = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';
const LEGADO_POLL_MS = Number(process.env.NEXT_PUBLIC_PAINEL_POLL_MS) || 5000;
const LEGADO_SHADOW_MS = Number(process.env.NEXT_PUBLIC_PAINEL_SHADOW_MS) || 10000;

export function DiagnosticoLegado() {
  const [tab, setTab] = useState(0), [data, setData] = useState<any>({}), [connected, setConnected] = useState(false);
  const [shadowTab, setShadowTab] = useState(0), [shadowData, setShadowData] = useState<any>({});
  const [preview, setPreview] = useState(false);
  const [readonly, setReadonly] = useState(true);
  const readonlyRef = useRef(true);
  useEffect(() => { fetch('/api/painel/mode').then(r => r.ok ? r.json() : null).then(v => { readonlyRef.current = v?.readonly !== false; setReadonly(readonlyRef.current); }).catch(() => { /* ignore */ }); }, []);
  useEffect(() => { fetch('/api/painel/preview-meta').then(r => r.ok ? r.json() : null).then(v => setPreview(v?.synthetic === true)).catch(() => { /* ignore */ }); }, []);
  async function refresh() {
    try {
      const paths = ['/status', '/live', '/scoreboard', '/curve', '/status'];
      const result = await Promise.all(paths.map(p => fetch('/api/painel' + p).then(r => { if (!r.ok) throw new Error('API unavailable'); return r.json(); })));
      setData(Object.fromEntries(legadoPages.map((p, i) => [p, result[i]]))); setConnected(true);
    } catch { setConnected(false); }
  }
  async function refreshShadow() {
    try {
      const structure = await fetch('/api/painel/shadow/structure?symbol=frxEURUSD').then(r => r.json());
      const confidence = await fetch('/api/painel/shadow/confidence').then(r => r.json());
      const validation = await fetch('/api/painel/shadow/validation').then(r => r.json());
      setShadowData({ structure, confidence, validation });
    } catch { /* ignore */ }
  }
  useEffect(() => { refresh(); const id = setInterval(refresh, LEGADO_POLL_MS); return () => clearInterval(id); }, []);
  useEffect(() => { refreshShadow(); const id = setInterval(refreshShadow, LEGADO_SHADOW_MS); return () => clearInterval(id); }, []);
  const value = data[legadoPages[tab]];
  const running = connected && typeof data['Hoje']?.running === 'boolean' ? data['Hoje'].running : null;
  return <>
    <div className="v7-cfg-sub"><h3>Painéis anteriores e diagnósticos (legado)</h3><p>Abas antigas e SOMBRA/DEMO, via /api/painel/*. Somente leitura quando o modo é readonly.</p></div>
    <div className="v7-cfg-secao v7-legacy-diag">
      {preview && <div className="shadow-badge" role="status">PRÉVIA SINTÉTICA / DEMO - dados fictícios, somente leitura</div>}
      <header><span className="health">● {connected ? 'Conectado' : 'Reconectando…'}</span> <span className="badge">{running === true ? 'Motor rodando' : running === false ? 'Motor parado' : 'Estado desconhecido / Sem conexão'}</span></header>
      <nav>{legadoPages.map((p, i) => <button key={p} aria-current={tab === i} onClick={() => setTab(i)}>{p}</button>)}<button aria-current={tab === 5} onClick={() => setTab(5)}>Sombra</button></nav>
      <section><h1>{tab === 5 ? 'Sombra' : legadoPages[tab]}</h1>{!connected ? <p>Sem conexão. Tentando reconectar automaticamente.</p> : tab !== 5 && <pre>{JSON.stringify(value, null, 2)}</pre>}
        {tab === 5 && <ShadowPanelLegado data={shadowData} activeTab={shadowTab} setActiveTab={setShadowTab} />}
        {tab === 4 && running === true && <button className="danger" disabled={readonly} title={readonly ? 'Modo somente leitura: controle desabilitado nesta execução' : undefined} onClick={async () => { if (readonlyRef.current) return; await fetch(legadoApi + '/stop', { method: 'POST' }); refresh(); }}>Parar tudo</button>}
        {tab === 4 && running === false && <button className="success" disabled={readonly} title={readonly ? 'Modo somente leitura: controle desabilitado nesta execução' : undefined} onClick={async () => { if (readonlyRef.current) return; await fetch(legadoApi + '/start', { method: 'POST' }); refresh(); }}>Retomar</button>}
        {running === false && <p className="dangerText">Parada de emergência ativa. Motor parado.</p>}
      </section>
    </div>
  </>;
}

function ShadowPanelLegado({ data, activeTab, setActiveTab }: any) {
  const s = data.structure || {};
  const c = data.confidence || {};
  const v = data.validation || {};
  const entries = c.entries || [];
  const latest = entries[0] || null;
  return (
    <div className="shadow-panel">
      <div className="shadow-badge">SOMBRA / DEMO</div>
      <nav className="shadow-tabs">
        {legadoShadowPages.map((p, i) => (
          <button key={p} aria-current={activeTab === i} onClick={() => setActiveTab(i)}>{p}</button>
        ))}
      </nav>
      {activeTab === 0 && <StructureViewLegado structure={s} />}
      {activeTab === 1 && <ConfidenceViewLegado confidence={c} latest={latest} />}
      {activeTab === 2 && <ValidationViewLegado validation={v} />}
    </div>
  );
}

function StructureViewLegado({ structure }: any) {
  const dash = structure.dashboard || [];
  const pivots = dash.filter((d: any) => d.type?.startsWith('pivot_'));
  const fvgs = dash.filter((d: any) => d.type?.startsWith('fvg_'));
  const breaks = dash.filter((d: any) => d.type?.match(/^(bos|msb)_/));
  return (
    <div>
      <h2>Estrutura de Preço ({structure.symbol || '—'})</h2>
      {structure.message && <p>{structure.message}</p>}
      {!structure.message && (
        <>
          <div className="counts">
            <span>Pivôs: {structure.pivots_count || 0}</span>
            <span>FVGs: {structure.fvgs_count || 0}</span>
            <span>BOS/MSB: {structure.breaks_count || 0}</span>
          </div>
          <div className="charts">
            <SvgChartLegado pivots={pivots} fvgs={fvgs} breaks={breaks} />
          </div>
          <details>
            <summary>Detalhes (JSON)</summary>
            <pre>{JSON.stringify(dash, null, 2)}</pre>
          </details>
        </>
      )}
    </div>
  );
}

function ConfidenceViewLegado({ confidence, latest }: any) {
  const entries = confidence.entries || [];
  if (!latest && entries.length === 0) {
    return <div><h2>Confiança</h2><p>{confidence.message || 'sem dados de confiança'}</p></div>;
  }
  return (
    <div>
      <h2>Medidor de Confiança 0-100</h2>
      {latest && (
        <div className="confidence-card">
          <div className="score-circle" style={{ ['--score' as any]: latest.score } as React.CSSProperties}>
            <span>{latest.score}</span>
          </div>
          {!latest.calibrated && <span className="badge-nao-calibrado">não calibrado</span>}
          <div className="razoes">
            {latest.razoes?.map((r: string, i: number) => <div key={i}>&bull; {r}</div>)}
          </div>
          <div className="componentes">
            <strong>Componentes:</strong>
            <ul>
              {Object.entries(latest.componentes || {}).map(([k, v]: [string, any]) => (
                <li key={k}>{k}: {Number(v).toFixed(2)}</li>
              ))}
            </ul>
          </div>
          <div className="meta">Decisão: {latest.decision_id} | Domínio: {latest.domain}</div>
        </div>
      )}
      <details>
        <summary>Histórico ({entries.length} entradas)</summary>
        <pre>{JSON.stringify(entries, null, 2)}</pre>
      </details>
    </div>
  );
}

function ValidationViewLegado({ validation }: any) {
  const bin = validation.binary || {};
  return (
    <div>
      <h2>Validação Fora da Amostra</h2>
      <div className="validation-grid">
        <ModeValidationLegado mode="binary" data={bin} />
      </div>
    </div>
  );
}

function ModeValidationLegado({ mode, data }: any) {
  const calibrated = data.calibrated === true;
  const bands = data.bands || [];
  const bandsWithData = bands.filter((b: any) => b.count > 0);
  return (
    <div className={`mode-card ${calibrated ? 'calibrated' : 'not-calibrated'}`}>
      <h3>{mode.toUpperCase()} {calibrated ? '✅ CALIBRADO' : '❌ NÃO CALIBRADO'}</h3>
      <p>Total: {data.total_decisions} | Treino: {data.train_count} | Teste: {data.test_count}</p>
      <p>Brier: {data.brier_score?.toFixed(4)}</p>
      <p>{data.reason}</p>
      <table>
        <thead><tr><th>Faixa</th><th>n</th><th>Acerto</th><th>Brier</th></tr></thead>
        <tbody>
          {bandsWithData.map((b: any) => (
            <tr key={b.band}>
              <td>{b.band}</td>
              <td>{b.count}</td>
              <td>{(b.win_rate * 100).toFixed(1)}%</td>
              <td>{b.brier_contrib?.toFixed(4)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SvgChartLegado({ pivots, fvgs, breaks }: any) {
  const allEvents = [...pivots, ...fvgs, ...breaks];
  if (allEvents.length === 0) return <p>Sem eventos de estrutura para exibir.</p>;
  const epochs = allEvents.map((e: any) => [e.epoch_start, e.epoch_end].filter((x: any) => x != null)).flat();
  const prices = allEvents.map((e: any) => {
    const vals = [];
    if (e.price != null) vals.push(e.price);
    if (e.extra?.top != null) vals.push(e.extra.top);
    if (e.extra?.bottom != null) vals.push(e.extra.bottom);
    return vals;
  }).flat();
  const minEpoch = Math.min(...epochs);
  const maxEpoch = Math.max(...epochs);
  const minPrice = Math.min(...prices);
  const maxPrice = Math.max(...prices);
  const width = 600;
  const height = 300;
  const padding = 40;
  const epochRange = maxEpoch - minEpoch || 1;
  const priceRange = maxPrice - minPrice || 1;
  const x = (epoch: number) => padding + ((epoch - minEpoch) / epochRange) * (width - 2 * padding);
  const y = (price: number) => height - padding - ((price - minPrice) / priceRange) * (height - 2 * padding);
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} style={{ border: '1px solid #ccc', background: '#fafafa' }}>
      <defs>
        <pattern id="grid" width="20" height="20" patternUnits="userSpaceOnUse">
          <path d="M 20 0 L 0 0 0 20" fill="none" stroke="#e0e0e0" strokeWidth="0.5" />
        </pattern>
      </defs>
      <rect width={width} height={height} fill="url(#grid)" />
      {[0, 0.25, 0.5, 0.75, 1].map((frac) => (
        <text key={frac} x={padding - 5} y={height - padding - frac * (height - 2 * padding)} textAnchor="end" fontSize="10" fill="#666">
          {(minPrice + frac * priceRange).toFixed(2)}
        </text>
      ))}
      {pivots.map((p: any, i: number) => (
        <line
          key={`pivot-${i}`}
          x1={x(p.epoch_start)}
          y1={y(p.price)}
          x2={Math.max(x(p.epoch_start) + 8, x(p.epoch_end))}
          y2={y(p.price)}
          stroke={p.type === 'pivot_high' ? '#e53935' : '#43a047'}
          strokeWidth="3"
          strokeLinecap="round"
          strokeDasharray="5,5"
        />
      ))}
      {fvgs.map((f: any, i: number) => {
        const top = f.extra?.top ?? f.price;
        const bottom = f.extra?.bottom ?? f.price;
        const fill = f.type === 'fvg_bullish' ? 'rgba(67, 160, 71, 0.15)' : 'rgba(229, 57, 53, 0.15)';
        const stroke = f.type === 'fvg_bullish' ? '#43a047' : '#e53935';
        return (
          <rect
            key={`fvg-${i}`}
            x={x(f.epoch_start)}
            y={y(top)}
            width={Math.max(2, x(f.epoch_end) - x(f.epoch_start))}
            height={Math.abs(y(bottom) - y(top))}
            fill={fill}
            stroke={stroke}
            strokeWidth="1"
            strokeDasharray={f.extra?.filled ? '3,3' : 'none'}
          />
        );
      })}
      {breaks.map((b: any, i: number) => (
        <circle
          key={`break-${i}`}
          cx={x(b.epoch_start)}
          cy={y(b.price)}
          r={6}
          fill={b.type.startsWith('bos') ? '#1e88e5' : '#fb8c00'}
        />
      ))}
      <g fontSize="10" transform={`translate(${padding}, ${padding})`}>
        <text x={0} y={0} fill="#e53935">■ Pivot High</text>
        <text x={0} y={15} fill="#43a047">■ Pivot Low</text>
        <text x={120} y={0} fill="#43a047">▣ FVG Bullish</text>
        <text x={120} y={15} fill="#e53935">▣ FVG Bearish</text>
        <text x={260} y={0} fill="#1e88e5">● BOS</text>
        <text x={260} y={15} fill="#fb8c00">● MSB/CHoCH</text>
      </g>
    </svg>
  );
}
