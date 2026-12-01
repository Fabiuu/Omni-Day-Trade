// Universo de 25 pares Forex (mesma lista de engine/data/forex_universe_20261112.py).
// Um pytest compara esta lista com a constante Python.
export const FOREX_PARES: string[] = [
  'frxAUDCAD',
  'frxAUDCHF',
  'frxAUDJPY',
  'frxAUDNZD',
  'frxAUDUSD',
  'frxEURAUD',
  'frxEURCAD',
  'frxEURCHF',
  'frxEURGBP',
  'frxEURJPY',
  'frxEURNZD',
  'frxEURUSD',
  'frxGBPAUD',
  'frxGBPCAD',
  'frxGBPCHF',
  'frxGBPJPY',
  'frxGBPNZD',
  'frxGBPUSD',
  'frxNZDJPY',
  'frxNZDUSD',
  'frxUSDCAD',
  'frxUSDCHF',
  'frxUSDJPY',
  'frxUSDMXN',
  'frxUSDPLN',
];

export function rotuloPar(simbolo: string): string {
  return simbolo.slice(3, 6) + '/' + simbolo.slice(6);
}
