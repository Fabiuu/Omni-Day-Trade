'use client';
import { useEffect, useRef, useState } from 'react';
import ForexStatusPanel from './ForexStatusPanel';
import BackupAviso from './BackupAviso';
import SaudeAviso from './SaudeAviso';
import RecusasAviso from './RecusasAviso';

const pages = ['Hoje', 'Operação ao vivo', 'Placar dos agentes', 'Curva de resultado', 'Limites e disciplina'];
const shadowPages = ['Estrutura', 'Confiança', 'Validação'];
const api = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';

// f9w (decisão registrada): intervalos de polling por env de build
// (NEXT_PUBLIC_*), defaults INALTERADOS (5000/10000). Subir o
// intervalo reduz RAM/CPU do renderer; medir antes de adotar.
const POLL_MS = Number(process.env.NEXT_PUBLIC_PAINEL_POLL_MS) || 5000;
const SHADOW_MS = Number(process.env.NEXT_PUBLIC_PAINEL_SHADOW_MS) || 10000;

export default function Home() {
  const [tab, setTab] = useState(0), [data, setData] = useState<any>({}), [connected, setConnected] = useState(false);
  const [shadowTab, setShadowTab] = useState(0), [shadowData, setShadowData] = useState<any>({});
  const [preview, setPreview] = useState(false);
  // Modo de EXECUCAO (decisão registrada): readonly=true ate o modo chegar
  // (seguro por padrao). GETs SEMPRE via proxy local /api/painel/*
  // (Driver 05:12 bloqueio 1); POSTs /start,/stop so no modo completo.
  const [readonly, setReadonly] = useState(true);
  const readonlyRef = useRef(true);
  useEffect(() => { fetch('/api/painel/mode').then(r => r.ok ? r.json() : null).then(v => { readonlyRef.current = v?.readonly !== false; setReadonly(readonlyRef.current); }).catch(() => {}); }, []);
  useEffect(() => { fetch('/api/painel/preview-meta').then(r => r.ok ? r.json() : null).then(v => setPreview(v?.synthetic === true)).catch(() => {}); }, []);
  async function refresh() {
    try {
      const paths = ['/status', '/live', '/scoreboard', '/curve', '/status'];
      const result = await Promise.all(paths.map(p => fetch('/api/painel' + p).then(r => { if (!r.ok) throw new Error('API unavailable'); return r.json(); })));
      setData(Object.fromEntries(pages.map((p, i) => [p, result[i]]))); setConnected(true);
    } catch { setConnected(false); }
  }
  async function refreshShadow() {
    try {
      const structure = await fetch('/api/painel/shadow/structure?symbol=R_100').then(r => r.json());
      const confidence = await fetch('/api/painel/shadow/confidence').then(r => r.json());
      const validation = await fetch('/api/painel/shadow/validation').then(r => r.json());
      setShadowData({ structure, confidence, validation });
    } catch { /* ignore */ }
  }
  useEffect(() => { refresh(); const id = setInterval(refresh, POLL_MS); return () => clearInterval(id); }, []);
  useEffect(() => { refreshShadow(); const id = setInterval(refreshShadow, SHADOW_MS); return () => clearInterval(id); }, []);
  const value = data[pages[tab]];
  const running = connected && typeof data['Hoje']?.running === 'boolean' ? data['Hoje'].running : null;
  return <main className="app-shell"><BackupAviso /><SaudeAviso /><RecusasAviso /><ForexStatusPanel /><details className="legacy"><summary>Painéis anteriores e diagnósticos</summary>{preview && <div className="shadow-badge" role="status">PRÉVIA SINTÉTICA / DEMO - dados fictícios, somente leitura</div>}<header><span className="health">● {connected ? 'Conectado' : 'Reconectando…'}</span><span className="badge">{running === true ? 'Motor rodando' : running === false ? 'Motor parado' : 'Estado desconhecido / Sem conexão'}</span></header>
    <nav>{pages.map((p, i) => <button key={p} aria-current={tab === i} onClick={() => setTab(i)}>{p}</button>)}<button aria-current={tab === 5} onClick={() => setTab(5)}>Sombra</button></nav>
    <section><h1>{tab === 5 ? 'Sombra' : pages[tab]}</h1>{!connected ? <p>Sem conexão. Tentando reconectar automaticamente.</p> : tab !== 5 && <pre>{JSON.stringify(value, null, 2)}</pre>}
      {tab === 5 && <ShadowPanel data={shadowData} activeTab={shadowTab} setActiveTab={setShadowTab} />}
      {tab === 4 && running === true && <button className="danger" disabled={readonly} title={readonly ? 'Modo somente leitura: controle desabilitado nesta execução' : undefined} onClick={async () => { if (readonlyRef.current) return; await fetch(api + '/stop', { method: 'POST' }); refresh(); }}>Parar tudo</button>}
      {tab === 4 && running === false && <button className="success" disabled={readonly} title={readonly ? 'Modo somente leitura: controle desabilitado nesta execução' : undefined} onClick={async () => { if (readonlyRef.current) return; await fetch(api + '/start', { method: 'POST' }); refresh(); }}>Retomar</button>}
      {running === false && <p className="dangerText">Parada de emergência ativa. Motor parado.</p>}
    </section></details></main>;
}

function ShadowPanel({ data, activeTab, setActiveTab }: any) {
  const s = data.structure || {};
  const c = data.confidence || {};
  const v = data.validation || {};
  const entries = c.entries || [];
  const latest = entries[0] || null;

  return (
    <div className="shadow-panel">
      <div className="shadow-badge">SOMBRA / DEMO</div>
      <nav className="shadow-tabs">
        {shadowPages.map((p, i) => (
          <button key={p} aria-current={activeTab === i} onClick={() => setActiveTab(i)}>{p}</button>
        ))}
      </nav>
      {activeTab === 0 && <StructureView structure={s} />}
      {activeTab === 1 && <ConfidenceView confidence={c} latest={latest} />}
      {activeTab === 2 && <ValidationView validation={v} />}
    </div>
  );
}

function StructureView({ structure }: any) {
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
            <SvgChart pivots={pivots} fvgs={fvgs} breaks={breaks} />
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

function ConfidenceView({ confidence, latest }: any) {
  const entries = confidence.entries || [];
  if (!latest && entries.length === 0) {
    return <div><h2>Confiança</h2><p>{confidence.message || 'sem dados de confiança'}</p></div>;
  }

  return (
    <div>
      <h2>Medidor de Confiança 0-100</h2>
      {latest && (
        <div className="confidence-card">
          <div className="score-circle" style={{ ["--score" as any]: latest.score } as React.CSSProperties}>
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

function ValidationView({ validation }: any) {
  const bin = validation.binary || {};

  return (
    <div>
      <h2>Validação Fora da Amostra</h2>
      <div className="validation-grid">
        <ModeValidation mode="binary" data={bin} />
      </div>
    </div>
  );
}

function ModeValidation({ mode, data }: any) {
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

function SvgChart({ pivots, fvgs, breaks }: any) {
  // Simple SVG chart showing pivots (horizontal lines), FVGs (rectangles), breaks (markers)
  const allEvents = [...pivots, ...fvgs, ...breaks];
  if (allEvents.length === 0) return <p>Sem eventos de estrutura para exibir.</p>;

  // Find min/max epoch and price for scaling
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
      {/* Grid */}
      <defs>
        <pattern id="grid" width="20" height="20" patternUnits="userSpaceOnUse">
          <path d="M 20 0 L 0 0 0 20" fill="none" stroke="#e0e0e0" strokeWidth="0.5"/>
        </pattern>
      </defs>
      <rect width={width} height={height} fill="url(#grid)" />

      {/* Y axis labels */}
      {[0, 0.25, 0.5, 0.75, 1].map((frac) => (
        <text key={frac} x={padding - 5} y={height - padding - frac * (height - 2 * padding)} textAnchor="end" fontSize="10" fill="#666">
          {(minPrice + frac * priceRange).toFixed(2)}
        </text>
      ))}

      {/* Pivots - horizontal lines */}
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

      {/* FVGs - rectangles */}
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

      {/* Breaks - markers */}
      {breaks.map((b: any, i: number) => (
        <circle
          key={`break-${i}`}
          cx={x(b.epoch_start)}
          cy={y(b.price)}
          r={6}
          fill={b.type.startsWith('bos') ? '#1e88e5' : '#fb8c00'}
        />
      ))}

      {/* Legend */}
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
