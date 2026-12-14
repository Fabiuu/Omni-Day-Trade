// Item 27: relatorio offline, exporta CSV local dos trades do relay.
export function tradesParaCsv(trades: Array<Record<string, unknown>>): string {
  if (!trades.length) return '';
  const cols = Object.keys(trades[0]);
  const linhas = trades.map(t => cols.map(c => String(t[c] ?? '')).join(','));
  return [cols.join(','), ...linhas].join('\n');
}
