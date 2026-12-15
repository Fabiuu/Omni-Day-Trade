// Item 27: relatorio offline, exporta CSV local dos trades do relay.
export function tradesParaCsv(trades: Array<Record<string, unknown>>): string {
  if (!trades.length) return '';
  const cols = Object.keys(trades[0]);
  const linhas = trades.map(t => cols.map(c => String(t[c] ?? '')).join(','));
  return [cols.join(','), ...linhas].join('\n');
}
export function tradesParaHtml(trades: Array<Record<string, unknown>>): string {
  if (!trades.length) return '<p>Sem operacoes.</p>';
  const cols = Object.keys(trades[0]);
  const head = cols.map(c => `<th>${c}</th>`).join('');
  const rows = trades.map(t => '<tr>' + cols.map(c => `<td>${String(t[c] ?? '')}</td>`).join('') + '</tr>').join('');
  return `<table><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table>`;
}
