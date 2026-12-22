// ui-v7: tela de Configuracao Inicial igual a maquete v7 (Drive 13X_xNv
// + ui-reference 261fbfc). VISUAL PURO neste commit: organiza as
// conexoes ja existentes; botoes e campos desabilitados ate a aprovacao
// dos prints pelo o dono. Sem dados do usuario, sem escrita, sem
// buy-path. Estados (Conectar/Testar/Funcionando) sao estaticos da
// maquete e viram dados reais so depois do OK.
import { cookies } from 'next/headers';
import { redirect } from 'next/navigation';
import { getOwnerSessionFromCookies } from '../../lib/panel-auth';
import DerivCard from './deriv-card';
import VERSAO from '../../lib/versao';
import { NvidiaCard, GoogleCard, SenhaBackupRow, PrefsSection, LlmReservasSection, RelayCard, CallMeBotCard, OperacaoSection, StakeSection, LimitesSection, RecusasRealSection, FlagsSection, PaineisAnterioresSection, RecortesSection, AgentesStatusSection, DiagnosticoSection, InvalidParseSection, DiagnosticoLegado, PrimeiraAberturaSection, ExportImportSection } from './config-extras';

// v22x36b (aprovado pelo main 21:19): /config ganha o MESMO gate da raiz.
// Antes a rota era publica na Vercel (qualquer um abria a tela de
// configuracao). No build de export local (PAINEL_EXPORT=1) o gate e
// pulado como na home - o acesso local ja e do dono.
export default async function ConfigPage() {
  if (process.env.PAINEL_EXPORT !== '1') {
    const session = await getOwnerSessionFromCookies(await cookies());
    if (!session) redirect('/login');
  }
  return <section className="v7" aria-label="Omni Day Trade, configuração inicial">
    <div className="v7-stage"><div className="v7-art" aria-hidden="true"/>
        <div className="v7-screen v7-config-screen">
      <header className="v7-top">
        <div className="v7-brand"><img className="v7-brand-icon" src="/apple-touch-icon.png" alt=""/><div><b>Omni Day Trade</b><small>Trade · Analyze · Evolve</small></div></div>
        {/* bug de producao 06/12: as abas eram <span> sem link — depois
            da engrenagem nao havia volta clicavel ao painel. Início e
            Painel voltam a /; Configurações marca a pagina atual.
            Ajuda segue span: nao existe pagina de ajuda. */}
        <nav className="v7-navtabs" aria-label="Navegação">
          <a className="v7-navtab" href="/"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 10.5L12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/></svg>Início</a>
          <a className="v7-navtab" href="/"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 3v18h18"/><rect x="7" y="12" width="3" height="6"/><rect x="12" y="8" width="3" height="10"/><rect x="17" y="5" width="3" height="13"/></svg>Painel</a>
          <a className="v7-navtab on" href="/config" aria-current="page"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M19.1 4.9L17 7M7 17l-2.1 2.1"/></svg>Configurações</a>
          <span className="v7-navtab"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 015.8 1c0 2-3 2.5-3 4"/><path d="M12 17h.01"/></svg>Ajuda</span>
        </nav>
        <span className="v7-demo-drop">DEMO<svg width="9" height="9" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"><path d="M6 9l6 6 6-6"/></svg></span>
      </header>
      <div className="v7-welcome">
        <h1>Bem-vindo ao <span>Omni Day Trade</span></h1>
        <p>Configure suas conexões e comece a operar com inteligência.</p>
      </div>
      <div className="v7-config-grid">
        <aside className="v7-side-rail v7-glass">
          <div className="v7-rail-item"><span className="v7-ri"><svg width="14" height="14" viewBox="0 0 40 40" fill="none"><circle cx="20" cy="20" r="3" fill="currentColor"/><ellipse cx="20" cy="20" rx="16" ry="6.5" stroke="currentColor" strokeWidth="2"/><ellipse cx="20" cy="20" rx="16" ry="6.5" stroke="currentColor" strokeWidth="2" transform="rotate(60 20 20)"/></svg></span><span>Inteligência em Tempo Real</span></div>
          <div className="v7-rail-item"><span className="v7-ri"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M13 2L4.5 12.5H11L10 22l8.5-10.5H12L13 2z"/></svg></span><span>Decisões Mais Precisas</span></div>
          <div className="v7-rail-item"><span className="v7-ri"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg></span><span>Segurança Avançada</span></div>
          <div className="v7-rail-item"><span className="v7-ri"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 3v18h18"/><rect x="7" y="12" width="3" height="6"/><rect x="12" y="8" width="3" height="10"/><rect x="17" y="5" width="3" height="13"/></svg></span><span>Performance Máxima</span></div>
        </aside>
        <article className="v7-config-panel v7-glass">
          <div className="v7-cp-head">
            <svg className="v7-cp-logo" viewBox="0 0 40 40" fill="none"><circle cx="20" cy="20" r="3" fill="#a855f7"/><ellipse cx="20" cy="20" rx="17" ry="7" stroke="#8b5cf6" strokeWidth="2"/><ellipse cx="20" cy="20" rx="17" ry="7" stroke="#e879f9" strokeWidth="2" transform="rotate(60 20 20)"/></svg>
            <div>
              <h2>Configuração Inicial</h2>
              <p>Conecte suas contas e serviços para ativar todos os recursos da plataforma.</p>
            </div>
            <span className="v7-cp-eta"><svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>Tempo estimado: ~2 min</span>
          </div>
          <div className="v7-conn-grid">
            <GoogleCard />
            <DerivCard />
            <NvidiaCard />
          </div>
          <PrimeiraAberturaSection />
          <ExportImportSection />
          <LlmReservasSection />
          <RelayCard />
          <CallMeBotCard />
          <SenhaBackupRow />
          <PrefsSection />
          {/* ui/painel-novo (item 4): tudo que nao esta na referencia mora
              atras da engrenagem, nesta tela. */}
          <OperacaoSection />
          <StakeSection />
          <LimitesSection />
          <RecusasRealSection />
          <FlagsSection />
          <PaineisAnterioresSection />
          <RecortesSection />
          <AgentesStatusSection />
          <DiagnosticoSection />
          <InvalidParseSection />
          <DiagnosticoLegado />
        </article>
        <aside className="v7-journey v7-glass">
          <div className="v7-panel-title"><svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>SUA JORNADA</div>
          <div className="v7-j-step on"><span className="v7-jd"></span>Conecte suas contas</div>
          <div className="v7-j-step"><span className="v7-jd"></span>Configure os agentes</div>
          <div className="v7-j-step"><span className="v7-jd"></span>Ative os recursos</div>
          <div className="v7-j-step"><span className="v7-jd"></span>Comece a operar</div>
          <div className="v7-j-info"><b>ⓘ</b> Você pode alterar estas configurações a qualquer momento.</div>
        </aside>
      </div>
      <div className="v7-config-foot">
        {/* ui/painel-novo (§6 nº 2): versao REAL do build + modo, uma
            string so, mesma fonte no painel e no /config. */}
        <span className="v7-ver"><svg width="12" height="12" viewBox="0 0 40 40" fill="none"><circle cx="20" cy="20" r="3" fill="#a855f7"/><ellipse cx="20" cy="20" rx="17" ry="7" stroke="#8b5cf6" strokeWidth="2"/><ellipse cx="20" cy="20" rx="17" ry="7" stroke="#e879f9" strokeWidth="2" transform="rotate(60 20 20)"/></svg><b>Omni Day Trade</b>{VERSAO.rotulo} · DEMO</span>
      </div>
    </div>
    </div>
  </section>;
}
