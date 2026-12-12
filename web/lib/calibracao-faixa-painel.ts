// Amostra insuficiente por faixa de confiança no painel (item 12,
// follow-up da #395).
// A #395 marcou `amostra_insuficiente_faixa` (true quando n < 30) em
// cada faixa de `analysis/calibracao_confianca.py::_faixas_com_wilson`
// e uma coluna `amostra` no relatorio.md. O painel NÃO consome esse
// relatorio: as faixas que ele exibe (seção DESEMPENHO, em
// app/config/config-extras.tsx) vêm do relay (`odt_status.desempenho`,
// repassado como está por lib/relay-painel.ts::adaptRelayStatus) e
// são montadas pelo motor em `engine/reporting_desempenho.calibracao`,
// que emite só {faixa, n, conf_media, acerto} — sem a flag. Por isso
// o painel aplica aqui a MESMA regra da #395 ao `n` que já recebe
// (MIN_OPS_FAIXA = 30, igual a analysis/calibracao_confianca.py):
// faixa com n < 30 é amostra insuficiente. Se o relay um dia passar
// a enviar `amostra_insuficiente_faixa`, a flag é honrada (não
// inventa dado: a flag só confirma a mesma regra).
// A faixa continua exibida com N/prevista/real; só ganha o marcador.

export const MIN_OPS_FAIXA = 30;

export function isFaixaAmostraInsuficiente(faixa: unknown): boolean {
  if (typeof faixa !== 'object' || faixa === null) return false;
  const f = faixa as { amostra_insuficiente_faixa?: unknown; n?: unknown };
  if (f.amostra_insuficiente_faixa === true) return true;
  return typeof f.n === 'number' && Number.isFinite(f.n) && f.n < MIN_OPS_FAIXA;
}
