# Changelog do instalador (versão do `.iss` — FONTE ÚNICA)

Changelog do empacotamento/instalador (Inno), versionado por
`#define MyAppVersion` em `installer/omni_day_trade.iss`. O release-please do repo sincroniza esta mesma versao (item 8).

## 1.1.0 (09/12)

- **Release do repo alinhada ao instalador (item 8)**: o release-please
  passa a sincronizar o `#define MyAppVersion` deste `.iss` (extra-files
  generico + marcador), sem `package.json` na raiz; a release fecha em
  1.1.0, a mesma versao do instalador. JUnit da main de referencia:
  14.203 casos, B=0, 7 skips, LOST=0.
- **Versão decidida pelo dono**: update por cima do 1.0.0 instalado, com
  o MESMO AppId — o instalador atualiza sem desinstalar e o indicador de
  atualização disponível compara só o X.Y.Z (1.1.0 > 1.0.0).
- **Desinstalação agora PRESERVA SEMPRE os dados do usuário**: `work\` e
  `data\` (banco, memórias dos agentes, backups e logs) NUNCA são
  apagados — o desinstalador remove só `app\`, `python\` e `evidence\`.
- **`/KEEPDATA=1` virou no-op de compatibilidade**: aceito, sem efeito —
  os dados são sempre preservados, não há mais pergunta na desinstalação.
- A raiz da instalação pode permanecer após desinstalar (com `work\` e
  `data\` dentro): isso é de propósito, aparece só no log da
  desinstalação, sem diálogo de erro para o usuário; a mensagem final do
  desinstalador informa ONDE os dados ficaram.
- Update 1.0.0 → 1.1.0 em pasta NÃO padrão coberto por teste
  (`test_update_100_para_110_pasta_nao_padrao`): `work\config\real.json`
  (modo DEMO/REAL salvo) e `work\config-local.json` (toggles do Ajustes)
  saem byte a byte iguais, junto com todo o `work\` + `data\` (prova do
  item 34).
- Novo `installer/mede_boot_painel.ps1`: mede RAM/CPU do boot até o
  painel abrir (referência do aceite 5); wiring no CI é frente da Muse.
- Nova guarda pré-push do `.iss`: `installer/update_dry.verifica_iss()`
  compila com ISCC de verdade quando ele existe no ambiente e, sem ele
  (Linux), faz a varredura estática que barra linha iniciando com `#`
  fora das diretivas ISPP válidas — pega o "Unknown preprocessor
  directive" antes do CI (testes em `tests/test_iss_guarda_pre_push.py`).
- `work\desinstalacao.log`: a desinstalação grava (APPEND, criando
  `work\` se não existir) o caminho dos dados preservados, em qualquer
  modo — inclusive silencioso — para o suporte achar depois.
