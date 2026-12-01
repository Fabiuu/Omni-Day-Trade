/** @type {import('next').NextConfig} */
// f9s (decisão registrada): PAINEL_EXPORT=1 gera o export estatico (out/)
// para a FastAPI servir (modo sem Node). Padrao inalterado: standalone.
// No modo export, web/app/api/** (route handlers) NAO pode existir -
// o script de build move o diretorio para fora durante o build.
module.exports = {
  output: process.env.PAINEL_EXPORT === '1' ? 'export' : 'standalone',
};
