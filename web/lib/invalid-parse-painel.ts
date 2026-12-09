// assistente: contagem de parse invalido por provedor/modelo na cadeia
// de noticias (analyst_news). Fonte: odt_erros — o relay drena
// invalid-responses.jsonl para odt_erros com papel=role e
// modelo=route label (PR #276: cada resposta invalida da cadeia vira
// 1 linha; o reason_code final 'invalid_parse' so aparece quando a
// cadeia inteira esgota). Cada linha aqui = 1 resposta invalida de 1
// provedor/modelo; agrupar por modelo mostra qual chave erra mais,
// para reordenar a cadeia por confiabilidade medida (sugestao
// registrada 09/12). Funcao pura, sem rede, sem segredo.
export interface InvalidParseLinha {
  ts_epoch?: number;
  papel?: string;
  modelo?: string;
  corpo?: string;
}
export interface InvalidParseContagem {
  modelo: string;
  contagem: number;
  ultimo_ts: number | null;
}

// Papel da cadeia de noticias: o sink on_invalid_response e ligado
// em todo agente com client, mas so analyst_news usa a cadeia com
// failover groq -> gemini -> openrouter (ODT_NEWS_CADEIA, #276).
export const PAPEL_CADEIA_NOTICIAS = 'analyst_news';

export function agregaInvalidParse(linhas: unknown): InvalidParseContagem[] {
  if (!Array.isArray(linhas)) return [];
  const mapa = new Map<string, InvalidParseContagem>();
  for (const l of linhas as InvalidParseLinha[]) {
    if (!l || typeof l !== 'object') continue;
    if (l.papel !== PAPEL_CADEIA_NOTICIAS) continue;
    const modelo = typeof l.modelo === 'string' && l.modelo.trim() ? l.modelo.trim() : null;
    if (!modelo) continue;
    const ts = typeof l.ts_epoch === 'number' && Number.isFinite(l.ts_epoch) ? l.ts_epoch : null;
    const atual = mapa.get(modelo);
    if (!atual) {
      mapa.set(modelo, { modelo, contagem: 1, ultimo_ts: ts });
    } else {
      atual.contagem += 1;
      if (ts !== null && (atual.ultimo_ts === null || ts > atual.ultimo_ts)) atual.ultimo_ts = ts;
    }
  }
  return Array.from(mapa.values()).sort((a, b) => (b.contagem - a.contagem) || ((b.ultimo_ts || 0) - (a.ultimo_ts || 0)));
}
