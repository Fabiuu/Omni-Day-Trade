// ABSTAIN no painel (issue #270/#279, data-side mergeado).
// O motor marca a abstencao com reason_code no voto (base.py devolve
// direction=None/confidence=None + reason_code; panel_json.py grava
// abstain=1 + abstain_reason no ciclo; o relay repassa o reason_code
// em agentes_motivos e o status local em reason_code). O painel
// renderizava esse voto como "Indisponível" (e o motivo sumia ate do
// tooltip), indistinguivel de agente fora do ar. Aqui fica o conjunto
// canonico de codigos que significam abstencao deliberada — nunca
// falha de infra — e o rotulo curto em PT para o tooltip.
//
// Proveniencia de cada codigo (nao inventar novos aqui sem o motor):
// - 'abstain': base.py (diag['abstain'], ex. mercado neutro);
//   ABSTAIN_CODES em engine/agents/directional_contract.py.
// - 'no_fresh_news': Fumi sem materia <=6h; ABSTAIN_CODES e
//   _RC_ABSTAIN_PANEL em engine/storage/panel_json.py.
// - 'collect_timeout': agente nao respondeu no prazo; ABSTAIN_CODES.
// - 'agent_error': excecao inesperada, abstencao registrada;
//   ABSTAIN_CODES (v22x36zi).
// - 'abstencao_modelo': modelo devolveu NONE/NA/null;
//   _RC_ABSTAIN_PANEL (e ABSENCE, nao presenca de quorum).
// - 'no_news_for_synthetic': Fumi em sintetico; _RC_ABSTAIN_PANEL
//   (e ABSENCE).
// - 'news_stale': noticia desatualizada (PR #276, guard news_stale).
// - 'invalid_parse': cadeia LLM esgotada com parse invalido
//   (PR #276, abstencao explicita, nunca CALL/PUT default).
// Fora do conjunto de proposito: 'model_unavailable' e
// 'invalid_response' sao falha do modelo, nao abstencao — seguem
// "Indisponível". Codigo desconhecido nunca vira ABSTAIN (fail-closed)
// e o rotulo devolve o proprio codigo, nunca esconde dado.
export const ABSTAIN_CODES: ReadonlySet<string> = new Set([
  'abstain',
  'no_fresh_news',
  'collect_timeout',
  'agent_error',
  'abstencao_modelo',
  'no_news_for_synthetic',
  'news_stale',
  'invalid_parse',
]);

export function isAbstainReason(code: unknown): code is string {
  return typeof code === 'string' && ABSTAIN_CODES.has(code);
}

const ROTULOS: Record<string, string> = {
  abstain: 'sem evidência para votar',
  no_fresh_news: 'sem notícia recente',
  collect_timeout: 'tempo de coleta esgotado',
  agent_error: 'erro do agente',
  abstencao_modelo: 'modelo absteve-se',
  no_news_for_synthetic: 'sem notícia (sintético)',
  news_stale: 'notícia desatualizada',
  invalid_parse: 'resposta inválida',
};

export function rotuloAbstain(code: string): string {
  const rotulo = ROTULOS[code];
  return typeof rotulo === 'string' && rotulo.length > 0 ? rotulo : code;
}
