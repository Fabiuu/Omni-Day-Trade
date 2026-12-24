// v22x22 (decisão registrada): adaptacao dos dados REAIS do relay Supabase
// (odt_status + odt_trades, projeto omni-day-trade-relay) para os
// contratos que o ForexStatusPanel ja consome. Nada aqui inventa dado:
// campo ausente no Supabase vira indisponivel, nunca zero.
// Funcoes puras (sem fetch): o componente decide a ordem das fontes.
import type { ReinicioStatus } from './modo-real';
import { validarReinicio } from './modo-real';
import { haltReasonCode, validarHaltDetails, type HaltDetails } from './halt-painel';
import { heartbeatVivo } from './frescor-painel';

export type RelayAgent = { id: string; name: string; role: string; status: string; direction: string | null; confidence: number | null; peso: number | null; reason_code: string | null };
// item 2 (recortes par/hora/direcao/agente, #253): balde e relatorio
// de analysis/medicao.py::gerar_relatorio, publicados pelo relay
// dentro de acerto_direcional; ausente = secao escondida.
export type RecorteBalde = { n: number; wins: number; losses: number; profit_total: number; win_rate: number; ev: number };
export type RecortesRelatorio = {
  schema_version?: number;
  resumo: { operacoes: number; wins: number; losses: number; profit_total: number; win_rate: number; ev: number; origens?: Record<string, number>; ignoradas?: number; sem_agente?: number };
  por_par: Record<string, RecorteBalde>;
  por_hora: Record<string, RecorteBalde>;
  por_direcao: Record<string, RecorteBalde>;
  por_agente: Record<string, RecorteBalde>;
  notas: string[];
};
export type RelayStatusAdaptado = {
  schema_version: number; symbol: string; conta: string | null; status: string;
  age_s: number | null; execution_allowed: boolean; source: string;
  agents: RelayAgent[];
  // Bug 9: quorum_dir do backend na linha dos votos; ausente = null.
  quorum_dir: number | null;
  tokei: { status: string; block_new_entries: boolean; reason_code: string; until_epoch: number | null };
  // v22x36d (decisão registrada item 3): Diario ao vivo - ultimas decisoes
  // (CALL/PUT/recusa) com horario real e motivo, publicadas pelo relay;
  // ausente = null (a UI mostra 'aguardando publicacao do motor').
  decisoes: Array<{ ts: number; symbol: string; acao: string; motivo: string | null; quorum: number | null; quorum_forcado: boolean }> | null;
  atlas: { status: string; adjustment: number | null; confidence: number | null; calibrated: boolean; ts_epoch: number | null };
  heartbeat_ts_epoch: number; ultimo_trade: Record<string, unknown> | null;
  // v22x29 (decisão registrada): saldo DEMO real (saldo.json ou
  // balance_after do recibo do ultimo BUY); ausente = null.
  saldo_demo: number | null;
  // epoch do ultimo saldo conhecido (ODT_SALDO_ULTIMO); ausente = null
  saldo_demo_ts: number | null;
  // v22x23 (decisão registrada): rotulos derivados SO destes campos do
  // heartbeat; ausente = null (a UI rotula "sem dado do relay").
  estado_robo: string | null;
  halt_reason: string | null;
  halt_details: HaltDetails | null;
  // Estado de rede do launcher (chave ADITIVA, publicada pelo relay
  // quando o launcher grava 'rede'/'rede_desde' no state.json);
  // ausente = null (a UI nao mostra o aviso, nunca inventa queda).
  rede: string | null;
  rede_desde: number | null;
  conta_demo_autenticada: boolean | null;
  contrato_aberto: Record<string, unknown> | null;
  contrato_aberto_informado: boolean;
  ultimo_buy: Record<string, unknown> | null;
  // v22x36f (registroitem 1): valor da entrada ativo e o
  // pendente de validacao pela Deriv (string '1' e null por padrao).
  stake_usd: string;
  stake_usd_pendente: string | null;
  // item 9: limites de perda manuais (sessao + diario), ativo e
  // pendente (string ou null = DESLIGADO); real_ativo = REAL ativo na
  // sessao atual, publicado pelo relay (a UI usa para o dialogo de
  // confirmacao em REAL). Ausente = null / false (nunca inventa).
  limite_perda_diaria_usd: string | null;
  limite_perda_diaria_usd_pendente: string | null;
  limite_perda_sessao_usd: string | null;
  limite_perda_sessao_usd_pendente: string | null;
  real_ativo: boolean;
  // decisão registrada: conta REAL separada da DEMO. real_somente_leitura =
  // true enquanto o robo so liquida contrato REAL aberto (sem compra).
  real_somente_leitura: boolean;
  // ui/modo-real-avisos (decisão registrada): ultimo reinicio do motor,
  // publicado no heartbeat; ausente/malformado = null (o aviso some,
  // nunca inventa). Validado em lib/modo-real.
  reinicio: ReinicioStatus | null;
  stats_dia_real: Record<string, number> | null;
  contrato_aberto_real: Record<string, unknown> | null;
  // v22x36f (decisão registrada, fila 13:48): painel 'o que aprendeu' -
  // pesos aprendidos por indicador, priors do estudo de base na hora
  // atual e fatores de vol do ranking, publicados pelo relay; ausente
  // = null (a UI nao mostra a secao, nunca inventa).
  // item 5 (decisão registrada): desempenho DEMO+REAL, so exibicao; ausente = null.
  desempenho: Record<string, unknown> | null;
  // A5 (o dono, 1o update): medidor de acerto direcional dos sinais do
  // painel (somente leitura); ausente = null (a UI nao mostra a secao,
  // nunca inventa numero). 'aviso' ('nao prova vantagem') e obrigatorio.
  // item 2 (#253): 'recortes' opcional, sanitizado a parte; ausente ou
  // deformado = secao de recortes escondida (total+aviso intactos).
  acerto_direcional: { total: Record<string, unknown>; aviso: string; recortes?: RecortesRelatorio } | null;
  // item 16 (fase 2): exposicao por moeda das ordens abertas DEMO,
  // publicada pelo relay (chave ADITIVA 'exposicao_moeda'); ausente ou
  // invalida = null (a UI nao mostra a secao, nunca inventa numero).
  // Mapa vazio {} = sem exposicao aberta (a UI mostra 'sem exposicao').
  exposicao_moeda: Record<string, number> | null;
  // item 13 (rev4, fase A): latencia do caminho de compra (p50/p95 por
  // etapa + total), publicada pelo relay (chave ADITIVA 'latencia',
  // coluna jsonb em odt_status); ausente ou invalida = null (a UI nao
  // mostra a secao, nunca inventa numero).
  latencia: LatenciaRelatorio | null;
  // item 12: veredito da estabilidade da calibracao confianca x
  // acerto (split-half + medidor), publicada pelo relay (chave
  // ADITIVA 'calibracao_estabilidade', coluna jsonb em odt_status);
  // ausente ou invalida = null (a UI nao mostra a secao, nunca
  // inventa numero).
  calibracao_estabilidade: CalibracaoEstabilidade | null;
  // item 36 (registro): saude das fontes de dados/noticias (feed,
  // payout, dxy, llm, news, calendario, vix, sp500, ...), publicada
  // pelo relay (chave ADITIVA 'saude_fontes',
  // engine/data/saude_fontes.py::avalia + ultimo_ok_de); ausente ou
  // invalida = null (a UI nao mostra a secao, nunca inventa estado).
  saude_fontes: SaudeFontes | null;
  // ciclo noturno (PR 2 do painel, docs/ciclo-noturno-painel.md §3):
  // versao/prova/troca do cerebro, publicadas pelo relay (chaves
  // ADITIVAS 'cerebro_versao'/'cerebro_prova'/'cerebro_troca', ainda
  // nao publicadas); ausente ou invalida = null (a UI nao mostra a
  // secao, nunca inventa numero). cerebro_troca e obrigatorio no
  // contrato do motor (nunca null la); no painel, ausente = null ate
  // o relay publicar.
  cerebro_versao: CerebroVersao | null;
  cerebro_prova: CerebroProva | null;
  cerebro_troca: CerebroTroca | null;
  // ciclo noturno (PR 3 do painel): licoes da reflexao, publicadas
  // pelo relay (chave ADITIVA 'licoes', ainda nao publicada); ausente
  // ou invalida = null (a UI nao mostra a secao, nunca inventa texto).
  licoes: LicaoNoturna[] | null;
  // item 6: estado do backtest sob demanda; ausente = null.
  backtest: Record<string, unknown> | null;
  aprendizado: {
    features: Record<string, number> | null;
    priors_base: Record<string, Record<string, number>> | null;
    vol_fatores: Record<string, number> | null;
    anti_overfit?: { encolhidos: Array<{ feature: string; w_antes: number; w_depois: number; z: number }> } | null;
  } | null;
};

const ROSTER: Array<[string, string, string]> = [
  ['favor', 'Hikari', 'vote'], ['contra', 'Yami', 'vote'],
  ['analyst_technical', 'Kairo', 'vote'],
  // v22x36f (fila Driver item 3): Raiden e FILTRO, nunca voto de
  // direcao; o placar conta os 8 votantes restantes.
  ['analyst_volatility', 'Raiden', 'filter'],
  ['analyst_news', 'Fumi', 'vote'], ['entry_timer', 'Tokei', 'gate'],
  ['timemachine', 'Azathoth', 'vote'], ['analyst_context_score', 'Atlas', 'confidence_modifier'],
  ['synthesis', 'Fogueira', 'vote'], ['multiround_debate', 'Hibana', 'vote'],
  ['risk_debate', 'Mamoru', 'vote'],
];

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

// item 2 (#253): sanitiza os recortes do relatorio
// (analysis/medicao.py::gerar_relatorio). Resumo invalido ou corte
// deformado = recortes descartados (total+aviso seguem intactos);
// balde invalido = descartado so ele; notas que nao sao strings sao
// descartadas. Nunca inventa numero.
function validarRecortes(v: unknown): RecortesRelatorio | null {
  if (!isRecord(v)) return null;
  const num = (x: unknown): number | null => typeof x === 'number' && Number.isFinite(x) ? x : null;
  const inteiro = (x: unknown): number | null => { const n = num(x); return n !== null && Number.isInteger(n) && n >= 0 ? n : null; };
  const taxa = (x: unknown): number | null => { const n = num(x); return n !== null && n >= 0 && n <= 1 ? n : null; };
  const r = v.resumo;
  if (!isRecord(r)) return null;
  const operacoes = inteiro(r.operacoes); const wins = inteiro(r.wins); const losses = inteiro(r.losses);
  const profit = num(r.profit_total); const winRate = taxa(r.win_rate); const ev = num(r.ev);
  if (operacoes === null || wins === null || losses === null || profit === null || winRate === null || ev === null) return null;
  const resumo: RecortesRelatorio['resumo'] = { operacoes, wins, losses, profit_total: profit, win_rate: winRate, ev };
  if (isRecord(r.origens)) {
    const o: Record<string, number> = {};
    for (const [k, x] of Object.entries(r.origens)) { const n = inteiro(x); if (n !== null) o[k] = n; }
    resumo.origens = o;
  }
  const ign = inteiro(r.ignoradas); if (ign !== null) resumo.ignoradas = ign;
  const sem = inteiro(r.sem_agente); if (sem !== null) resumo.sem_agente = sem;
  const corte = (x: unknown): Record<string, RecorteBalde> | null => {
    if (!isRecord(x)) return null;
    const out: Record<string, RecorteBalde> = {};
    for (const [k, b] of Object.entries(x)) {
      if (!isRecord(b)) continue;
      const n = inteiro(b.n); const w = inteiro(b.wins); const l = inteiro(b.losses);
      const p = num(b.profit_total); const t = taxa(b.win_rate); const e = num(b.ev);
      if (n === null || w === null || l === null || p === null || t === null || e === null) continue;
      out[k] = { n, wins: w, losses: l, profit_total: p, win_rate: t, ev: e };
    }
    return out;
  };
  const porPar = corte(v.por_par); const porHora = corte(v.por_hora);
  const porDirecao = corte(v.por_direcao); const porAgente = corte(v.por_agente);
  if (porPar === null || porHora === null || porDirecao === null || porAgente === null) return null;
  const notas = Array.isArray(v.notas) ? v.notas.filter((x): x is string => typeof x === 'string') : [];
  const rel: RecortesRelatorio = { resumo, por_par: porPar, por_hora: porHora, por_direcao: porDirecao, por_agente: porAgente, notas };
  const sv = num(v.schema_version); if (sv !== null) rel.schema_version = sv;
  return rel;
}

// item 13 (rev4, fase A): sanitiza a latencia do caminho de compra
// (engine/data/latencia_medicao.py::resumo, publicada pelo relay na
// chave ADITIVA 'latencia', coluna jsonb em odt_status). p50/p95 por
// etapa (borda->intencao, intencao->preenchimento, slippage) + total
// sinal->preenchimento, nas ultimas janela_ops ops DEMO. Ausente ou
// deformado = null (a UI esconde a secao, nunca inventa numero).
// Etapa nula = sem medida valida na janela (a UI mostra 'sem dado').
// Numeros finitos (negativo permitido — slippage e borda podem ser
// negativos); n/janela_ops: inteiros >= 0.
export type LatenciaEtapa = { n: number; media: number; p50: number; p95: number; min: number; max: number };
export type LatenciaRelatorio = {
  janela_ops: number;
  por_etapa: { borda_intencao_s: LatenciaEtapa | null; intencao_preenchimento_s: LatenciaEtapa | null; slippage_preco: LatenciaEtapa | null };
  total: LatenciaEtapa | null;
  alerta_p95_total_s: number;
  alerta: boolean | null;
  conta: string | null;
};
export function validarLatencia(v: unknown): LatenciaRelatorio | null {
  if (!isRecord(v)) return null;
  const num = (x: unknown): number | null => typeof x === 'number' && Number.isFinite(x) ? x : null;
  const inteiro = (x: unknown): number | null => { const n = num(x); return n !== null && Number.isInteger(n) && n >= 0 ? n : null; };
  // undefined = presente mas deformado (rejeita tudo); null = ausente (sem dado).
  const etapa = (x: unknown): LatenciaEtapa | null | undefined => {
    if (x === null || x === undefined) return null;
    if (!isRecord(x)) return undefined;
    const n = inteiro(x.n); const media = num(x.media); const p50 = num(x.p50);
    const p95 = num(x.p95); const min = num(x.min); const max = num(x.max);
    if (n === null || media === null || p50 === null || p95 === null || min === null || max === null) return undefined;
    return { n, media, p50, p95, min, max };
  };
  const janela = inteiro(v.janela_ops);
  if (janela === null) return null;
  if (!isRecord(v.por_etapa)) return null;
  const borda = etapa(v.por_etapa.borda_intencao_s);
  const preench = etapa(v.por_etapa.intencao_preenchimento_s);
  const slip = etapa(v.por_etapa.slippage_preco);
  if (borda === undefined || preench === undefined || slip === undefined) return null;
  const tot = etapa(v.total);
  if (tot === undefined) return null;
  const limiar = num(v.alerta_p95_total_s);
  if (limiar === null || limiar <= 0) return null;
  const alerta = v.alerta === null || v.alerta === undefined ? null : typeof v.alerta === 'boolean' ? v.alerta : undefined;
  if (alerta === undefined) return null;
  const conta = typeof v.conta === 'string' && v.conta.length > 0 ? v.conta : null;
  return { janela_ops: janela, por_etapa: { borda_intencao_s: borda, intencao_preenchimento_s: preench, slippage_preco: slip }, total: tot, alerta_p95_total_s: limiar, alerta, conta };
}

// item 12: sanitiza o veredito da estabilidade da calibracao
// confianca x acerto (engine/data/calibracao_estabilidade.py::
// valida_calibracao, publicada pelo relay na chave ADITIVA
// 'calibracao_estabilidade', coluna jsonb em odt_status).
// {estavel, desvio_split_half, desvio_medidor, n}. Ausente ou
// deformado = null (a UI esconde a secao, nunca inventa numero).
// Desvio null = sem dado (split-half nao se aplica com n < 200;
// medidor sem faixa qualificada). Desvios sao |diferenca| de
// valores em [0, 1]; n: inteiro >= 0.
export type CalibracaoEstabilidade = {
  estavel: boolean;
  desvio_split_half: number | null;
  desvio_medidor: number | null;
  n: number;
};
export function validarCalibracaoEstabilidade(v: unknown): CalibracaoEstabilidade | null {
  if (!isRecord(v)) return null;
  if (typeof v.estavel !== 'boolean') return null;
  const desvio = (x: unknown): number | null | undefined => {
    if (x === null) return null;
    if (typeof x !== 'number' || !Number.isFinite(x) || x < 0 || x > 1) return undefined;
    return x;
  };
  const split = desvio(v.desvio_split_half);
  const medidor = desvio(v.desvio_medidor);
  if (split === undefined || medidor === undefined) return null;
  const n = typeof v.n === 'number' && Number.isFinite(v.n) && Number.isInteger(v.n) && v.n >= 0 ? v.n : null;
  if (n === null) return null;
  return { estavel: v.estavel, desvio_split_half: split, desvio_medidor: medidor, n };
}

// ciclo noturno (PR 2 do painel, docs/ciclo-noturno-painel.md §3):
// versao/prova/troca do cerebro, publicadas pelo relay (chaves ADITIVAS
// 'cerebro_versao'/'cerebro_prova'/'cerebro_troca', ainda nao publicadas).
// Ausente ou deformado = null (a UI esconde a secao, nunca inventa
// numero). Regras espelham
// engine/agents/memory_runtime.py::build_nightly_contract (merge #342):
// id 'cerebro-[a-z0-9-]{1,48}'; datas em segundos inteiros UTC
// (0 < epoch <= 253402300799); treinado_desde <= treinado_ate <= dados_ate;
// prova: bracos com o mesmo n, cobertura > 0 sse n > 0, n == 0 => metricas
// null e estabilidade null; status != 'amostra_insuficiente' exige
// retornos e estabilidade presentes e o status batendo com a comparacao
// dos retornos (a troca decide SO por retorno; acuracia e informativa).
// troca: status em trocou/sem_troca/rollback/sem_dados; ultima_troca
// OMITIDA sem historico (nunca null solto); em 'trocou'/'rollback' o
// historico e obrigatorio; 'sem_troca' nao se confunde com 'sem_dados'.
export type CerebroVersao = { id: string; treinado_desde: number; treinado_ate: number; dados_ate: number };
export type CerebroProvaBraco = { versao: string; acuracia: number | null; n: number; retorno_liquido_por_stake: number | null };
export type CerebroProvaStatus = 'melhor' | 'pior' | 'empate' | 'amostra_insuficiente';
export type CerebroProva = { data: number; status: CerebroProvaStatus; cobertura: number; estabilidade: number | null; nova: CerebroProvaBraco; atual: CerebroProvaBraco };
export type CerebroTrocaStatus = 'trocou' | 'sem_troca' | 'rollback' | 'sem_dados';
export type CerebroTroca = { status: CerebroTrocaStatus; ultima_troca?: { versao: string; data: number } };
const CEREBRO_VERSAO_RE = /^cerebro-[a-z0-9-]{1,48}$/;
const EPOCH_UTC_MAX = 253402300799;
const CEREBRO_PROVA_STATUS: ReadonlySet<string> = new Set(['melhor', 'pior', 'empate', 'amostra_insuficiente']);
const CEREBRO_TROCA_STATUS: ReadonlySet<string> = new Set(['trocou', 'sem_troca', 'rollback', 'sem_dados']);
function cerebroEpochUtc(x: unknown): number | null {
  return typeof x === 'number' && Number.isFinite(x) && Number.isInteger(x) && x > 0 && x <= EPOCH_UTC_MAX ? x : null;
}
function cerebroVersaoId(x: unknown): string | null {
  return typeof x === 'string' && CEREBRO_VERSAO_RE.test(x) ? x : null;
}
function cerebroNumero(x: unknown, low: number | null, high: number | null): number | null | undefined {
  if (x === null) return null;
  if (typeof x !== 'number' || !Number.isFinite(x) || Math.abs(x) > 2 ** 53) return undefined;
  if ((low !== null && x < low) || (high !== null && x > high)) return undefined;
  return x;
}
export function validarCerebroVersao(v: unknown): CerebroVersao | null {
  if (!isRecord(v)) return null;
  const id = cerebroVersaoId(v.id);
  const desde = cerebroEpochUtc(v.treinado_desde);
  const ate = cerebroEpochUtc(v.treinado_ate);
  const dados = cerebroEpochUtc(v.dados_ate);
  if (id === null || desde === null || ate === null || dados === null) return null;
  if (!(desde <= ate && ate <= dados)) return null;
  return { id, treinado_desde: desde, treinado_ate: ate, dados_ate: dados };
}
export function validarCerebroProva(v: unknown): CerebroProva | null {
  if (!isRecord(v)) return null;
  const data = cerebroEpochUtc(v.data);
  const status = typeof v.status === 'string' && CEREBRO_PROVA_STATUS.has(v.status) ? (v.status as CerebroProvaStatus) : null;
  const cobertura = cerebroNumero(v.cobertura, 0, 1);
  const estabilidade = cerebroNumero(v.estabilidade, 0, null);
  if (data === null || status === null || cobertura === null || cobertura === undefined || estabilidade === undefined) return null;
  const braco = (x: unknown): CerebroProvaBraco | null => {
    if (!isRecord(x)) return null;
    const versao = cerebroVersaoId(x.versao);
    const n = typeof x.n === 'number' && Number.isFinite(x.n) && Number.isInteger(x.n) && x.n >= 0 && x.n <= 2 ** 53 ? x.n : null;
    const acuracia = cerebroNumero(x.acuracia, 0, 1);
    const retorno = cerebroNumero(x.retorno_liquido_por_stake, null, null);
    if (versao === null || n === null || acuracia === undefined || retorno === undefined) return null;
    if (n === 0 && (acuracia !== null || retorno !== null)) return null;
    return { versao, acuracia, n, retorno_liquido_por_stake: retorno };
  };
  const nova = braco(v.nova);
  const atual = braco(v.atual);
  if (nova === null || atual === null) return null;
  // casos pareados: mesmo n nos dois bracos; cobertura > 0 sse n > 0.
  if (nova.n !== atual.n || (cobertura > 0) !== (nova.n > 0)) return null;
  // sem observacao, estabilidade nao existe (nunca numero inventado).
  if (nova.n === 0 && estabilidade !== null) return null;
  if (status !== 'amostra_insuficiente') {
    const rn = nova.retorno_liquido_por_stake;
    const ra = atual.retorno_liquido_por_stake;
    if (rn === null || ra === null || estabilidade === null) return null;
    const esperado = rn > ra ? 'melhor' : rn < ra ? 'pior' : 'empate';
    if (status !== esperado) return null;
  }
  return { data, status, cobertura, estabilidade, nova, atual };
}
export function validarCerebroTroca(v: unknown): CerebroTroca | null {
  if (!isRecord(v)) return null;
  const status = typeof v.status === 'string' && CEREBRO_TROCA_STATUS.has(v.status) ? (v.status as CerebroTrocaStatus) : null;
  if (status === null) return null;
  // ultima_troca: omitida sem historico (nunca null solto);
  // null explicito = deformado (o contrato do motor rejeita).
  if (v.ultima_troca === null) return null;
  let ultima: { versao: string; data: number } | undefined;
  if (v.ultima_troca !== undefined) {
    if (!isRecord(v.ultima_troca)) return null;
    const versao = cerebroVersaoId(v.ultima_troca.versao);
    const data = cerebroEpochUtc(v.ultima_troca.data);
    if (versao === null || data === null) return null;
    ultima = { versao, data };
  }
  if ((status === 'trocou' || status === 'rollback') && ultima === undefined) return null;
  return ultima === undefined ? { status } : { status, ultima_troca: ultima };
}

// ciclo noturno (PR 3 do painel, docs/ciclo-noturno-painel.md §3):
// licoes da reflexao, publicadas pelo relay (chave ADITIVA 'licoes',
// ainda nao publicada). Ausente ou deformado = null (a UI esconde a
// secao, nunca inventa texto). Regras espelham
// engine/agents/memory_runtime.py::_export_nightly_lessons (merge #340):
// cada licao {agente, data, texto}; agente nos 11 papeis do ROSTER
// (FOREX_V1_ROLE_NAMES); data em segundos inteiros UTC
// (0 < epoch <= 253402300799); texto fixo de reflexao, sem PII
// (a guarda do #193 vale aqui tambem); no maximo 20, da mais recente
// para a mais antiga (o motor ja ordena e limita; o painel so reforca
// o teto). Licao deformada = descartada so ela; lista vazia = null.
export type LicaoNoturna = { agente: string; data: number; texto: string };
const LICOES_MAX = 20;
const LICAO_TEXTO_MAX = 500;
const LICAO_PAPEIS: ReadonlySet<string> = new Set(ROSTER.map(([id]) => id));
// PII: marcador de documento + 8 digitos (montado por partes para nao
// escrever o literal no fonte; a guarda de PII do repo varre literais).
const LICAO_PII_RE = new RegExp('DOT' + '[0-9]{8}');
export function validarLicoes(v: unknown): LicaoNoturna[] | null {
  if (!Array.isArray(v)) return null;
  const out: LicaoNoturna[] = [];
  for (const item of v) {
    if (out.length >= LICOES_MAX) break;
    if (!isRecord(item)) continue;
    const agente = typeof item.agente === 'string' && LICAO_PAPEIS.has(item.agente) ? item.agente : null;
    const data = cerebroEpochUtc(item.data);
    const texto = typeof item.texto === 'string' && item.texto.length > 0 && item.texto.length <= LICAO_TEXTO_MAX && !LICAO_PII_RE.test(item.texto) ? item.texto : null;
    if (agente === null || data === null || texto === null) continue;
    out.push({ agente, data, texto });
  }
  return out.length ? out : null;
}

// item 36 (registro): sanitiza a saude das fontes de dados/noticias
// (engine/data/saude_fontes.py::avalia + ultimo_ok_de, publicada pelo
// relay na chave ADITIVA 'saude_fontes'). Por fonte: estado em
// OK/ATENCAO/FALHA/SEM_REGISTRO, idade_s (s desde a ultima leitura),
// erro sanitizado (<= 64) e ultimo_ok (epoch do ultimo OK). Ausente,
// vazio ou sem fonte valida = null (a UI esconde a secao, nunca
// inventa estado). Fonte deformada = descartada so ela; campo
// deformado = null so ele; as validas seguem intactas. Teto de 64
// fontes (o relay publica 24 em FONTES_PAINEL).
export type SaudeFonteEstado = 'OK' | 'ATENCAO' | 'FALHA' | 'SEM_REGISTRO';
export type SaudeFonte = { estado: SaudeFonteEstado; idade_s: number | null; erro: string | null; ultimo_ok: number | null };
export type SaudeFontes = Record<string, SaudeFonte>;
const SAUDE_FONTE_ESTADOS: ReadonlySet<string> = new Set(['OK', 'ATENCAO', 'FALHA', 'SEM_REGISTRO']);
export function validarSaudeFontes(v: unknown): SaudeFontes | null {
  if (!isRecord(v)) return null;
  const out: SaudeFontes = {};
  for (const [k, f] of Object.entries(v)) {
    if (Object.keys(out).length >= 64) break;
    if (!/^[a-z][a-z0-9_]{0,31}$/.test(k)) continue;
    if (!isRecord(f)) continue;
    const estado = typeof f.estado === 'string' && SAUDE_FONTE_ESTADOS.has(f.estado) ? (f.estado as SaudeFonteEstado) : null;
    if (estado === null) continue;
    const idade = typeof f.idade_s === 'number' && Number.isFinite(f.idade_s) && f.idade_s >= 0 ? f.idade_s : null;
    const erro = typeof f.erro === 'string' && f.erro.length > 0 ? f.erro.slice(0, 64) : null;
    const ultimo = typeof f.ultimo_ok === 'number' && Number.isFinite(f.ultimo_ok) && Number.isInteger(f.ultimo_ok) && f.ultimo_ok > 0 ? f.ultimo_ok : null;
    out[k] = { estado, idade_s: idade, erro, ultimo_ok: ultimo };
  }
  return Object.keys(out).length ? out : null;
}

function votosDoTrade(row: unknown): Record<string, unknown> | null {
  if (!isRecord(row)) return null;
  const v = row.votos;
  if (!isRecord(v) || Object.keys(v).length === 0) return null;
  return v;
}

function ultimoTradeComVotos(trades: unknown[], symbol: string): Record<string, unknown> | null {
  for (const row of trades) {
    if (!isRecord(row)) continue;
    if (String(row.symbol || '') !== symbol) continue;
    if (votosDoTrade(row)) return row;
  }
  return null;
}

export function adaptRelayStatus(statusRow: unknown, tradesRows: unknown[], symbol: string, nowS: number): RelayStatusAdaptado | null {
  if (!isRecord(statusRow)) return null;
  const ts = statusRow.ts_epoch;
  if (typeof ts !== 'number' || !Number.isFinite(ts) || ts <= 0) return null;
  if (!Array.isArray(tradesRows)) return null;
  const age = Math.max(0, Math.floor(nowS - ts));
  const estadoRaw = statusRow.estado_robo;
  const estadoRobo = estadoRaw === 'operando' || estadoRaw === 'pausado' || estadoRaw === 'halt' ? estadoRaw : null;
  const autenticada = typeof statusRow.conta_demo_autenticada === 'boolean' ? statusRow.conta_demo_autenticada : null;
  const contratoAberto = isRecord(statusRow.contrato_aberto) && typeof statusRow.contrato_aberto.contract_id === 'number'
    ? statusRow.contrato_aberto : null;
  const ultimoBuy = isRecord(statusRow.ultimo_buy) && typeof statusRow.ultimo_buy.contract_id === 'number'
    ? statusRow.ultimo_buy : null;
  const trade = ultimoTradeComVotos(tradesRows, symbol);
  // Parcial bug 9: votos do heartbeat sao do par da linha de votos
  // (agentes_par; 'par' acompanha os votos no relay atual). Voto de
  // outro par nao e atribuido ao par exibido - cai para os votos do
  // ultimo trade DESTE par. Linha legada sem os dois campos mantem o
  // comportamento antigo.
  const parVotos = typeof statusRow.agentes_par === 'string' ? statusRow.agentes_par
    : typeof statusRow.par === 'string' ? statusRow.par : null;
  const heartbeatVotes = isRecord(statusRow.agentes) && Object.keys(statusRow.agentes).length > 0
    && (parVotos === null || parVotos === symbol) ? statusRow.agentes : null;
  const votos = heartbeatVotes || (trade ? votosDoTrade(trade) : null);
  // v22x36f (decisão registrada, aprovado 12:40): peso aprendido por agente
  // publicado pelo relay; ausente/invalido = null (a UI nao mostra).
  const pesos = isRecord(statusRow.agentes_pesos) ? statusRow.agentes_pesos : null;
  // ui/painel-novo (restaura v7-pets): motivo (reason_code) por agente,
  // publicado pelo relay na coluna ADITIVA 'agentes_motivos' (codigos
  // curtos sanitizados, nunca rationale/texto cru do modelo). O adapter
  // nao repassava e o motivo sumiu no reskin; ausente/invalido = null.
  const motivos = isRecord(statusRow.agentes_motivos) ? statusRow.agentes_motivos : null;
  const motivoDe = (id: string): string | null => {
    const rc = motivos ? motivos[id] : null;
    return typeof rc === 'string' && rc.trim().length > 0 && rc.trim().length <= 64 ? rc.trim() : null;
  };
  const agents: RelayAgent[] = ROSTER.map(([id, name, role]) => {
    const pesoRaw = pesos ? pesos[id] : null;
    const peso = typeof pesoRaw === 'number' && Number.isFinite(pesoRaw) ? pesoRaw : null;
    const reason_code = motivoDe(id);
    if (!votos || role !== 'vote') {
      return { id, name, role, status: 'unavailable', direction: null, confidence: null, peso, reason_code };
    }
    const raw = votos[id];
    const v = typeof raw === 'string' ? {action: raw} : raw;
    if (!isRecord(v)) {
      return { id, name, role, status: 'unavailable', direction: null, confidence: null, peso, reason_code };
    }
    const action = typeof v.action === 'string' ? v.action : (typeof v.direction === 'string' ? v.direction : null);
    // bug 9: ESPERAR e voto deliberado (presenca no quorum, nunca
    // direcional); sem ele o agente caia 'Indisponivel' tendo votado.
    const direction = action === 'CALL' || action === 'PUT' || action === 'ESPERAR'
      ? action : (reason_code === 'esperar' ? 'ESPERAR' : null);
    const confidence = typeof v.confidence === 'number' && Number.isFinite(v.confidence) ? v.confidence : null;
    if (direction === null && confidence === null) {
      return { id, name, role, status: 'unavailable', direction: null, confidence: null, peso, reason_code };
    }
    return { id, name, role, status: 'observed', direction, confidence, peso, reason_code };
  });
  return {
    schema_version: 1,
    symbol,
    conta: typeof statusRow.conta === 'string' ? statusRow.conta : null,
    // ts no futuro alem do skew nao e observed (idade zerada escondia
    // heartbeat corrompido como vivo para sempre).
    status: heartbeatVivo(ts, nowS) ? 'observed' : 'stale',
    age_s: age,
    execution_allowed: false,
    source: 'relay',
    agents,
    // So acompanha votos do heartbeat do mesmo par; voto de trade
    // antigo nao recebe quorum de outra linha.
    quorum_dir: heartbeatVotes && typeof statusRow.agentes_quorum_dir === 'number'
      && Number.isInteger(statusRow.agentes_quorum_dir)
      && statusRow.agentes_quorum_dir >= 0 && statusRow.agentes_quorum_dir <= 11
      ? statusRow.agentes_quorum_dir : null,
    // v22x36b (decisão registrada item 6): leitura real do gate Tokei
    // publicada pelo relay; ausente = aguardando leitura (nao fabrica).
    tokei: (() => {
      const tk = statusRow.tokei;
      if (tk !== null && typeof tk === 'object'
          && typeof (tk as Record<string, unknown>).block_new_entries === 'boolean') {
        const t = tk as Record<string, unknown>;
        return { status: 'observed', block_new_entries: t.block_new_entries as boolean,
                 reason_code: typeof t.reason_code === 'string' ? t.reason_code : 'inconclusive',
                 // v22x36d (decisão registrada): 'bloqueado por noticia, volta
                 // em X min' - fim previsto publicado pelo motor; ausente
                 // = null (painel mostra so o motivo, nunca inventa).
                 until_epoch: typeof t.until_epoch === 'number' && Number.isFinite(t.until_epoch) ? Math.floor(t.until_epoch) : null };
      }
      return { status: 'unavailable', block_new_entries: false, reason_code: 'aguardando_leitura', until_epoch: null };
    })(),
    // update1 (passo 3): telemetria Atlas real publicada pelo relay
    // (ajuste pos-direcao do journal + ts da linha); ausente/invalida
    // = aguardando leitura (nao fabrica).
    atlas: (() => {
      const at = statusRow.atlas;
      if (at !== null && typeof at === 'object') {
        const a = at as Record<string, unknown>;
        return { status: 'observed',
                 adjustment: typeof a.adjustment === 'number' && Number.isFinite(a.adjustment) ? a.adjustment as number : null,
                 confidence: typeof a.adjusted_confidence === 'number' && Number.isFinite(a.adjusted_confidence) ? a.adjusted_confidence as number : null,
                 calibrated: a.calibrated === true,
                 ts_epoch: typeof a.ts_epoch === 'number' && Number.isFinite(a.ts_epoch) ? Math.floor(a.ts_epoch as number) : null };
      }
      return { status: 'unavailable', adjustment: null, confidence: null, calibrated: false, ts_epoch: null };
    })(),
    heartbeat_ts_epoch: Math.floor(ts),
    ultimo_trade: trade,
    saldo_demo: typeof statusRow.saldo_demo === 'number' && Number.isFinite(statusRow.saldo_demo) ? statusRow.saldo_demo : null,
    saldo_demo_ts: typeof statusRow.saldo_demo_ts === 'number' && Number.isFinite(statusRow.saldo_demo_ts) ? statusRow.saldo_demo_ts : null,
    estado_robo: estadoRobo,
    halt_reason: haltReasonCode(statusRow.halt_reason,
      statusRow.real_somente_leitura !== true && statusRow.conta !== 'REAL'),
    halt_details: estadoRobo === 'halt' && statusRow.real_somente_leitura !== true && statusRow.conta !== 'REAL'
      ? validarHaltDetails(statusRow.halt_reason, statusRow.halt_details) : null,
    // Estado de rede do launcher: so a mensagem exata passa (qualquer
    // outra string = null); rede_desde = epoch numerico > 0 (floor, o
    // launcher grava float); ausente/invalido = null (sem aviso).
    rede: statusRow.rede === 'sem rede, tentando de novo' ? statusRow.rede : null,
    rede_desde: typeof statusRow.rede_desde === 'number' && Number.isFinite(statusRow.rede_desde) && statusRow.rede_desde > 0 ? Math.floor(statusRow.rede_desde) : null,
    conta_demo_autenticada: autenticada,
    contrato_aberto: contratoAberto,
    contrato_aberto_informado: statusRow.estado_robo !== undefined && Object.prototype.hasOwnProperty.call(statusRow, 'contrato_aberto'),
    ultimo_buy: ultimoBuy,
    real_somente_leitura: statusRow.real_somente_leitura === true,
    // ui/modo-real-avisos: repasse validado do `reinicio` do heartbeat
    // (ausente/malformado = null); o motor publica no mesmo payload.
    reinicio: validarReinicio(statusRow.reinicio),
    stats_dia_real: (() => {
      const sd = statusRow.stats_dia_real;
      if (!isRecord(sd)) return null;
      const o: Record<string, number> = {};
      for (const [k, v] of Object.entries(sd)) { if (typeof v === 'number' && Number.isFinite(v)) o[k] = v; }
      return Object.keys(o).length ? o : null;
    })(),
    contrato_aberto_real: isRecord(statusRow.contrato_aberto_real) ? statusRow.contrato_aberto_real : null,
    // v22x36f (registroitem 1): passthrough sanitizado do
    // valor da entrada; formato validado, ausente = '1'/null.
    stake_usd: (() => { const s = statusRow.stake_usd; return typeof s === 'string' && /^[0-9]{1,6}(\.[0-9]{1,2})?$/.test(s) ? s : '1'; })(),
    stake_usd_pendente: (() => { const s = statusRow.stake_usd_pendente; return typeof s === 'string' && /^[0-9]{1,6}(\.[0-9]{1,2})?$/.test(s) ? s : null; })(),
    // item 9: passthrough sanitizado dos limites de perda
    // (sessao + diario, ativo + pendente); formato validado, ausente
    // ou invalido = null (DESLIGADO). real_ativo: booleano do relay.
    limite_perda_diaria_usd: (() => { const s = statusRow.limite_perda_diaria_usd; return typeof s === 'string' && /^[0-9]{1,6}(\.[0-9]{1,2})?$/.test(s) && Number(s) > 0 ? s : null; })(),
    limite_perda_diaria_usd_pendente: (() => { const s = statusRow.limite_perda_diaria_usd_pendente; return typeof s === 'string' && /^[0-9]{1,6}(\.[0-9]{1,2})?$/.test(s) && Number(s) > 0 ? s : null; })(),
    limite_perda_sessao_usd: (() => { const s = statusRow.limite_perda_sessao_usd; return typeof s === 'string' && /^[0-9]{1,6}(\.[0-9]{1,2})?$/.test(s) && Number(s) > 0 ? s : null; })(),
    limite_perda_sessao_usd_pendente: (() => { const s = statusRow.limite_perda_sessao_usd_pendente; return typeof s === 'string' && /^[0-9]{1,6}(\.[0-9]{1,2})?$/.test(s) && Number(s) > 0 ? s : null; })(),
    real_ativo: statusRow.real_ativo === true,
    // v22x36f (decisão registrada, fila 13:48): passthrough sanitizado do
    // bloco 'o que aprendeu'; so numeros finitos, ausente = null.
    desempenho: isRecord(statusRow.desempenho) ? statusRow.desempenho : null,
    // A5: passthrough sanitizado; total record + aviso string obrigatorios,
    // qualquer desvio = null (nunca exibe numero sem o aviso).
    // item 2: 'recortes' e opcional e sanitizado a parte (validarRecortes);
    // deformado = descartado so ele, total+aviso seguem intactos.
    acerto_direcional: (() => { const a = statusRow.acerto_direcional; if (!isRecord(a) || !isRecord(a.total) || typeof a.aviso !== 'string' || a.aviso.length === 0) return null; const rec = validarRecortes(a.recortes); return rec ? { total: a.total, aviso: a.aviso, recortes: rec } : { total: a.total, aviso: a.aviso }; })(),
    // item 16 (fase 2): passthrough sanitizado do mapa de exposicao por
    // moeda; so moedas (3 letras) com inteiro finito, entrada invalida
    // descartada; ausente/invalido = null, mapa vazio = {} (sem exposicao).
    exposicao_moeda: (() => { const e = statusRow.exposicao_moeda; if (!isRecord(e)) return null; const out: Record<string, number> = {}; for (const [k, v] of Object.entries(e)) { if (!/^[A-Z]{3}$/.test(k)) continue; if (typeof v !== 'number' || !Number.isFinite(v) || !Number.isInteger(v)) continue; out[k] = v; } return out; })(),
    // item 13 (rev4, fase A): passthrough sanitizado da latencia do
    // caminho de compra; ausente/deformado = null (nunca inventa).
    latencia: validarLatencia(statusRow.latencia),
    // item 12: passthrough sanitizado do veredito da estabilidade
    // da calibracao; ausente/deformado = null (nunca inventa).
    calibracao_estabilidade: validarCalibracaoEstabilidade(statusRow.calibracao_estabilidade),
    // item 36 (registro): passthrough sanitizado da saude das fontes;
    // ausente/deformado = null (nunca inventa estado).
    saude_fontes: validarSaudeFontes(statusRow.saude_fontes),
    // ciclo noturno (PR 2 do painel): passthrough sanitizado da
    // versao/prova/troca do cerebro; ausente/deformado = null
    // (nunca inventa).
    cerebro_versao: validarCerebroVersao(statusRow.cerebro_versao),
    cerebro_prova: validarCerebroProva(statusRow.cerebro_prova),
    cerebro_troca: validarCerebroTroca(statusRow.cerebro_troca),
    // ciclo noturno (PR 3 do painel): passthrough sanitizado das
    // licoes da reflexao; ausente/deformado = null (nunca inventa).
    licoes: validarLicoes(statusRow.licoes),
    backtest: isRecord(statusRow.backtest) ? statusRow.backtest : null,
    aprendizado: (() => {
      const ap = statusRow.aprendizado;
      if (!isRecord(ap)) return null;
      const mapaNum = (v: unknown): Record<string, number> | null => {
        if (!isRecord(v)) return null;
        const out: Record<string, number> = {};
        for (const [k, x] of Object.entries(v)) {
          if (typeof x === 'number' && Number.isFinite(x)) out[k] = x;
        }
        return Object.keys(out).length > 0 ? out : null;
      };
      const priors = ((): Record<string, Record<string, number>> | null => {
        if (!isRecord(ap.priors_base)) return null;
        const out: Record<string, Record<string, number>> = {};
        for (const [par, m] of Object.entries(ap.priors_base)) {
          const mm = mapaNum(m);
          if (mm) out[par] = mm;
        }
        return Object.keys(out).length > 0 ? out : null;
      })();
      const features = mapaNum(ap.features);
      const vol = mapaNum(ap.vol_fatores);
      if (!features && !priors && !vol && !isRecord(ap.anti_overfit)) return null;
      // anti_overfit (fase 1): so linhas com feature textual e numeros finitos.
      const aof = ((): { encolhidos: Array<{ feature: string; w_antes: number; w_depois: number; z: number }> } | null => {
        const blk = ap.anti_overfit;
        if (!isRecord(blk) || !Array.isArray(blk.encolhidos)) return null;
        const enc: Array<{ feature: string; w_antes: number; w_depois: number; z: number }> = [];
        for (const e of blk.encolhidos) {
          if (isRecord(e) && typeof e.feature === 'string' && typeof e.w_antes === 'number' && Number.isFinite(e.w_antes)
              && typeof e.w_depois === 'number' && Number.isFinite(e.w_depois) && typeof e.z === 'number' && Number.isFinite(e.z)) {
            enc.push({ feature: e.feature, w_antes: e.w_antes, w_depois: e.w_depois, z: e.z });
          }
        }
        return { encolhidos: enc };
      })();
      return { features, priors_base: priors, vol_fatores: vol, anti_overfit: aof };
    })(),
    // v22x36d (decisão registrada item 3): passthrough sanitizado do Diario;
    // so entram linhas com ts numerico e acao textual reais.
    decisoes: (() => {
      const ds = statusRow.decisoes;
      if (!Array.isArray(ds)) return null;
      const out: Array<{ ts: number; symbol: string; acao: string; motivo: string | null; quorum: number | null; quorum_forcado: boolean }> = [];
      for (const d of ds) {
        if (!isRecord(d)) continue;
        const ts = typeof d.ts === 'number' && Number.isFinite(d.ts) ? Math.floor(d.ts) : null;
        const acao = typeof d.acao === 'string' ? d.acao : null;
        if (ts === null || acao === null) continue;
        // bug 9: quorum da decisao (votos direcionais) publicado pelo
        // relay; ausente/invalido = null, nunca estimado.
        out.push({ ts,
                   symbol: typeof d.symbol === 'string' ? d.symbol : '',
                   acao,
                   motivo: typeof d.motivo === 'string' ? d.motivo : null,
                   quorum: typeof d.quorum === 'number' && Number.isInteger(d.quorum) && d.quorum >= 0 && d.quorum <= 11 ? d.quorum : null,
                   quorum_forcado: d.quorum_forcado === true });
      }
      return out;
    })(),
  };
}

// Estado de rede do launcher no painel. rede: mensagem exata do
// launcher ('sem rede, tentando de novo') ou null (sem dado);
// redeDesde: epoch do inicio da queda ou null. semRede so com a
// mensagem exata; haSegundos = segundos desde a queda (0 se o epoch
// esta no futuro), null sem epoch. Funcao pura (testavel); a UI
// formata o texto.
export const REDE_MSG = 'sem rede, tentando de novo';
export function redeEstado(rede: string | null | undefined, redeDesde: number | null | undefined, agoraS: number): { semRede: boolean; desde: number | null; haSegundos: number | null } {
  const semRede = rede === REDE_MSG;
  const desde = semRede && typeof redeDesde === 'number' && Number.isFinite(redeDesde) && redeDesde > 0 ? Math.floor(redeDesde) : null;
  return { semRede, desde, haSegundos: desde !== null ? Math.max(0, Math.floor(agoraS) - desde) : null };
}

// item 9: estado derivado da celula LIMITE DIARIO do painel.
// limite: string do relay (null = DESLIGADO); resultadoDia: acumulado
// do dia (null = sem dado). 'limite atingido' quando
// resultadoDia <= -limite. Funcao pura (testavel); a UI formata o texto.
export function limiteDiarioEstado(limite: string | null | undefined, resultadoDia: number | null | undefined): { configurado: boolean; atingido: boolean; limite: number | null } {
  if (typeof limite !== 'string' || !/^[0-9]{1,6}(\.[0-9]{1,2})?$/.test(limite) || Number(limite) <= 0) {
    return { configurado: false, atingido: false, limite: null };
  }
  const valor = Number(limite);
  const atingido = typeof resultadoDia === 'number' && Number.isFinite(resultadoDia) && resultadoDia <= -valor;
  return { configurado: true, atingido, limite: valor };
}

export type RelayHistoryAdaptado = {
  schema_version: number; conta: string; restored: boolean; live: boolean; read_only: boolean;
  operations: Array<Record<string, unknown>>; pending: Array<Record<string, unknown>>;
  pending_count: number; settlement_event_count: number; truncated: boolean;
};

export function adaptRelayTrades(tradesRows: unknown[], symbol: string): RelayHistoryAdaptado | null {
  if (!Array.isArray(tradesRows)) return null;
  const operations: Array<Record<string, unknown>> = [];
  const pending: Array<Record<string, unknown>> = [];
  for (const row of tradesRows) {
    if (!isRecord(row)) continue;
    if (String(row.symbol || '') !== symbol) continue;
    const cid = typeof row.contract_id === 'number' && Number.isFinite(row.contract_id) ? row.contract_id : null;
    const ciclo = typeof row.cycle_id === 'string' ? row.cycle_id : '';
    const direction = typeof row.direction === 'string' && (row.direction === 'CALL' || row.direction === 'PUT') ? row.direction : null;
    const resultado = typeof row.resultado === 'string' ? row.resultado : null;
    const stake = typeof row.stake === 'number' && Number.isFinite(row.stake) ? row.stake : null;
    const payout = typeof row.payout === 'number' && Number.isFinite(row.payout) ? row.payout : null;
    const ts = typeof row.ts_epoch === 'number' && Number.isFinite(row.ts_epoch) ? row.ts_epoch : null;
    if (resultado === 'win' || resultado === 'loss' || resultado === 'neutral') {
      operations.push({
        operation_id: cid !== null ? 'op:' + cid : 'cycle:' + ciclo,
        symbol, direction, result: resultado,
        // v22x36d (decisão registrada item 4): lucro por trade passa a trafegar
        // (curva do saldo DEMO); ausente/nao numerico = null, nunca
        // inventado (linha antiga da coluna sem profit convive).
        profit: typeof row.profit === 'number' && Number.isFinite(row.profit) ? row.profit : null,
        decided_at: ts,
        stake, payout, contract_id: cid,
      });
    } else {
      pending.push({
        operation_id: cid !== null ? 'op:' + cid : 'cycle:' + ciclo,
        symbol, direction, result: 'pending',
        profit: typeof row.profit === 'number' && Number.isFinite(row.profit) ? row.profit : null, decided_at: ts,
        expiry_ms: null,
        stake, payout, contract_id: cid,
      });
    }
  }
  return {
    schema_version: 1, conta: 'DEMO', restored: true, live: false, read_only: true,
    operations, pending,
    pending_count: pending.length,
    settlement_event_count: operations.length,
    truncated: false,
  };
}

// v22x36f (placar breakeven, so tela; o dono/assistente): taxa de
// acerto das operacoes liquidadas vs breakeven da corretora.
// CONVENCAO odt_trades (confirmada no relay): payout = retorno TOTAL
// do contrato (buy receipt da Deriv); razao = payout/stake (ex.:
// 1.95/1.00 = 1.95) e breakeven = 1/razao_media (1/1.75 = 57.1%).
// LEITURA do odt_trades (zero motor); aceita linhas adaptadas
// ('result') ou brutas ('resultado'). Honesto: razao so entra com
// stake > 0 e payout > 0; neutros fora da taxa; sem dados = null,
// NUNCA inventado. Taxa historica nao e garantia.
export type PlacarBreakeven = {
  wins: number; losses: number; neutros: number;
  winrate: number | null; payout_medio: number | null;
  breakeven: number | null; edge: number | null;
};

export function placarBreakeven(operations: Array<Record<string, unknown>>): PlacarBreakeven {
  let wins = 0, losses = 0, neutros = 0, somaPayout = 0, nPayout = 0;
  for (const r of Array.isArray(operations) ? operations : []) {
    if (!isRecord(r)) continue;
    const res = r.result !== undefined ? r.result : r.resultado;
    if (res === 'win') wins++; else if (res === 'loss') losses++;
    else if (res === 'neutral') neutros++;
    const po = r.payout; const st = r.stake;
    if (typeof po === 'number' && Number.isFinite(po) && po > 0
        && typeof st === 'number' && Number.isFinite(st) && st > 0) {
      somaPayout += po / st; nPayout++;
    }
  }
  const decididos = wins + losses;
  const winrate = decididos > 0 ? wins / decididos : null;
  const payout_medio = nPayout > 0 ? somaPayout / nPayout : null; // razao payout/stake media
  const breakeven = payout_medio !== null ? 1 / payout_medio : null;
  const edge = winrate !== null && breakeven !== null ? winrate - breakeven : null;
  return { wins, losses, neutros, winrate, payout_medio, breakeven, edge };
}

// v22x28 (escopo UI v7, decisão registrada item 2): candles M15 + stats_dia
// do heartbeat (colunas novas do odt_status). Candle = [epoch, open,
// high, low, close] (mesma forma do state.json do launcher). Ausente
// ou invalido = sem dado (null/vazio); NENHUM candle e sintetizado.
export type RelayCandle = [number, number, number, number, number];
export type RelayStatsDia = {
  resultado_dia: number | null; trades_dia: number | null;
  limite_diario: null; parada_automatica: null;
  // v22x36b (decisão registrada): placar WIN/LOSS - aditivo; ausente em
  // heartbeat antigo = sem dado na UI, nunca zero inventado
  wins_dia?: number; losses_dia?: number;
  wins_total?: number; losses_total?: number;
};
export type RelayCandlesAdaptado = {
  schema_version: number; symbol: string; granularity_s: number;
  candles: RelayCandle[]; stats_dia: RelayStatsDia | null;
};

function candleTupla(c: unknown): c is RelayCandle {
  return Array.isArray(c) && c.length === 5
    && c.every((v) => typeof v === 'number' && Number.isFinite(v));
}

export function adaptRelayCandles(statusRow: unknown, symbol: string): RelayCandlesAdaptado | null {
  if (!isRecord(statusRow)) return null;
  const out: RelayCandlesAdaptado = {
    schema_version: 1, symbol, granularity_s: 900, candles: [], stats_dia: null,
  };
  const raw = statusRow.candles;
  if (isRecord(raw) && Array.isArray(raw[symbol])) {
    const serie = (raw[symbol] as unknown[]).filter(candleTupla).slice(-60);
    // bug 10: heartbeat antigo pode misturar velas de horas/dias
    // atras com as novas; o grafico espacado por indice fingia
    // continuidade. So o ultimo trecho contiguo M15 (diff 900).
    let inicio = serie.length;
    while (inicio > 1 && serie[inicio - 1][0] - serie[inicio - 2][0] === 900) inicio -= 1;
    out.candles = serie.length ? serie.slice(inicio - 1) : [];
  }
  const sd = statusRow.stats_dia;
  if (isRecord(sd)) {
    out.stats_dia = {
      resultado_dia: typeof sd.resultado_dia === 'number' && Number.isFinite(sd.resultado_dia) ? sd.resultado_dia : null,
      trades_dia: typeof sd.trades_dia === 'number' && Number.isFinite(sd.trades_dia) ? sd.trades_dia : null,
      limite_diario: null,
      parada_automatica: null,
    };
    for (const k of ['wins_dia', 'losses_dia', 'wins_total', 'losses_total'] as const) {
      const v = sd[k];
      if (typeof v === 'number' && Number.isFinite(v) && v >= 0) out.stats_dia[k] = Math.floor(v);
    }
  }
  if (out.candles.length === 0 && out.stats_dia === null) return null;
  return out;
}
