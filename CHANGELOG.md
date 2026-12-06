# Changelog

## [1.1.0-beta.1](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.0.0-beta.1...v1.1.0-beta.1) (2026-12-06)


### Features

* **#96:** runner de migracao PRAGMA user_version no connect() (NAO mergear sem OK do dono) ([#103](https://github.com/Fabiuu/Omni-Day-Trade/issues/103)) ([13e3e2f](https://github.com/Fabiuu/Omni-Day-Trade/commit/13e3e2f62bd0860db0597d4c8a2d955dc94468e5))
* **70:** fatia 2a - primitivas de reconciliacao pos-perda de recibo ([#75](https://github.com/Fabiuu/Omni-Day-Trade/issues/75)) ([701543c](https://github.com/Fabiuu/Omni-Day-Trade/commit/701543c8fb19de0a5de5ed0cd1eafb166594ca4c))
* adiciona schemas versionados para todos os coletores do inventário ([#53](https://github.com/Fabiuu/Omni-Day-Trade/issues/53)) ([435a24b](https://github.com/Fabiuu/Omni-Day-Trade/commit/435a24b1041ea8c0c0e19d24418bbf7524670abe))
* confianca exigida pelo payout (item 6, fase verificacao, sem wiring) ([#141](https://github.com/Fabiuu/Omni-Day-Trade/issues/141)) ([0dea135](https://github.com/Fabiuu/Omni-Day-Trade/commit/0dea135103bbf02d09ca0a3668b9dc47dd130df6))
* deriva loginid DEMO do token em tempo de execucao ([#193](https://github.com/Fabiuu/Omni-Day-Trade/issues/193)) ([41a0d0e](https://github.com/Fabiuu/Omni-Day-Trade/commit/41a0d0e89c32dbdd86f19e2649f55a05bdb4f994))
* **fase0 F3:** criterio puro de desligamento de flag (sem wiring) ([#99](https://github.com/Fabiuu/Omni-Day-Trade/issues/99)) ([7ebd64b](https://github.com/Fabiuu/Omni-Day-Trade/commit/7ebd64b346375aab5f3505761d92fecb2d3ea7aa))
* **fase0:** medidor de acerto por segmento + flags por episodio (readonly, fail-closed) ([#85](https://github.com/Fabiuu/Omni-Day-Trade/issues/85)) ([c084c2a](https://github.com/Fabiuu/Omni-Day-Trade/commit/c084c2af6262eacda352f931f144d12264ffd068))
* guardas estaticas do full no pre_pr (ordem registrada 03/12) ([#142](https://github.com/Fabiuu/Omni-Day-Trade/issues/142)) ([e72f7f5](https://github.com/Fabiuu/Omni-Day-Trade/commit/e72f7f53b386bb3dbe621781ff79405d9e0b5cc9))
* latencia da compra (p50/p95 por etapa + alerta) no status do relay (item 13 fase A) ([#140](https://github.com/Fabiuu/Omni-Day-Trade/issues/140)) ([1b11295](https://github.com/Fabiuu/Omni-Day-Trade/commit/1b11295e2b53f073cf2f86364218fd3f3f549b8e))
* medicao do payout do sinal, cotado vs usado, sem bloqueio (item 11, ordem registrada 03/12) ([#145](https://github.com/Fabiuu/Omni-Day-Trade/issues/145)) ([ef8e191](https://github.com/Fabiuu/Omni-Day-Trade/commit/ef8e1914fac3f8e89436b4e15e27e77fc678006d))
* medidor de acerto ON no fechamento de episodio DEMO (item A lote 1) ([#136](https://github.com/Fabiuu/Omni-Day-Trade/issues/136)) ([0035bcd](https://github.com/Fabiuu/Omni-Day-Trade/commit/0035bcd7d85807387380b4087e6fdbc264f5b99b))
* painel com fonte=relay pula rotas PC-locais (history/candles/backup) ([#183](https://github.com/Fabiuu/Omni-Day-Trade/issues/183)) ([339b71f](https://github.com/Fabiuu/Omni-Day-Trade/commit/339b71f5f728e7d0969bb79423b3216f241cc475))
* pipeline automatico do instalador com gate front-novo (T10) ([#195](https://github.com/Fabiuu/Omni-Day-Trade/issues/195)) ([19e1a4e](https://github.com/Fabiuu/Omni-Day-Trade/commit/19e1a4ebab9326093da55363ee5335262a987f3a))
* revisao semanal de domingo in-app no ciclo DEMO (item C) ([#139](https://github.com/Fabiuu/Omni-Day-Trade/issues/139)) ([1ac6b30](https://github.com/Fabiuu/Omni-Day-Trade/commit/1ac6b3048050e47efed6c1392f106712c9132bab))


### Bug Fixes

* **#70 fatia 2b runner:** recibo perdido na race da borda reconcilia e adota ([#80](https://github.com/Fabiuu/Omni-Day-Trade/issues/80)) ([a968085](https://github.com/Fabiuu/Omni-Day-Trade/commit/a968085cf579baf43855d7e3578ba6cc92527d37))
* adiciona correção para dispatch_refused resolved_no_buy ([fc927a0](https://github.com/Fabiuu/Omni-Day-Trade/commit/fc927a04986e7febc057ac8862086bcf6cf75cde)), closes [#64](https://github.com/Fabiuu/Omni-Day-Trade/issues/64)
* adocao admin grava resultado, lucro e placar (Refs [#70](https://github.com/Fabiuu/Omni-Day-Trade/issues/70)) ([#73](https://github.com/Fabiuu/Omni-Day-Trade/issues/73)) ([46455c4](https://github.com/Fabiuu/Omni-Day-Trade/commit/46455c4d713c91259e14ffa35c8fddab0e8e4f45))
* bootstrap cria ~/venv312 (python do codespace bloqueia pip --user; idempotente) ([#52](https://github.com/Fabiuu/Omni-Day-Trade/issues/52)) ([a15f203](https://github.com/Fabiuu/Omni-Day-Trade/commit/a15f203938c019226f2fcfc23527fca9e3efee19))
* **ci:** auto-merge so para Dependabot ([#86](https://github.com/Fabiuu/Omni-Day-Trade/issues/86)) ([323de0a](https://github.com/Fabiuu/Omni-Day-Trade/commit/323de0a979c98a304356cdd3070ad8f1c2c94b44))
* correcoes 30/11 + incidente 01/12 (B2/B3/B4/B5) — Closes [#64](https://github.com/Fabiuu/Omni-Day-Trade/issues/64) ([#67](https://github.com/Fabiuu/Omni-Day-Trade/issues/67)) ([c405088](https://github.com/Fabiuu/Omni-Day-Trade/commit/c405088b0ab5238de429cda64ed1e844a1bf0f1b))
* deriva base URL das rotas de auth da origem da requisição (preview login) ([#182](https://github.com/Fabiuu/Omni-Day-Trade/issues/182)) ([f1d2d55](https://github.com/Fabiuu/Omni-Day-Trade/commit/f1d2d555c2bea5d086c9661dc8b1d38d5cb4b549))
* descarta arquivo removido do manifesto de shards e inclui *_test.py no glob ([#185](https://github.com/Fabiuu/Omni-Day-Trade/issues/185)) ([8cae9a0](https://github.com/Fabiuu/Omni-Day-Trade/commit/8cae9a016335ce127f6676ba7345a9235d0f32b6))
* **ops:** identificadores partidos em supervisor_producao.ps1 (erro de parse) ([#118](https://github.com/Fabiuu/Omni-Day-Trade/issues/118)) ([c347cd8](https://github.com/Fabiuu/Omni-Day-Trade/commit/c347cd8542a7ec6300e8048d13191e4007d963dd))
* payout efetivo nunca 0.0 - provider da proposta DEMO (TOTAL), piso 1.75 logado e rejeicao paper contada ([#128](https://github.com/Fabiuu/Omni-Day-Trade/issues/128)) ([#134](https://github.com/Fabiuu/Omni-Day-Trade/issues/134)) ([3b41c5d](https://github.com/Fabiuu/Omni-Day-Trade/commit/3b41c5d981c615297fd3707af68d11d7197cc3ca))
* regua unica de payout 1.75 no backtest (ordem registrada 03/12) ([#144](https://github.com/Fabiuu/Omni-Day-Trade/issues/144)) ([c52c564](https://github.com/Fabiuu/Omni-Day-Trade/commit/c52c5646504029acd1f7b0b0a305b6d3fec60510))
* **relay:** segredo HMAC so de espacos falha fechado (503, nao assina) ([c77a37f](https://github.com/Fabiuu/Omni-Day-Trade/commit/c77a37f7d7a506f3a21a99e9c2f8ce761159a117))
* **runner:** universo25 para de quebrar o feed pos-[#71](https://github.com/Fabiuu/Omni-Day-Trade/issues/71) + testes alinhados ([#125](https://github.com/Fabiuu/Omni-Day-Trade/issues/125)) ([a62d832](https://github.com/Fabiuu/Omni-Day-Trade/commit/a62d8321ded56aebb05f82a80b81521855eac3a8))
* **tests:** injeta state_writer no loop_continuo - mata flake do relogio real (Closes [#55](https://github.com/Fabiuu/Omni-Day-Trade/issues/55)) ([#56](https://github.com/Fabiuu/Omni-Day-Trade/issues/56)) ([adf5f0c](https://github.com/Fabiuu/Omni-Day-Trade/commit/adf5f0c065961097fd1bca5f91749afa1d81dc1b))
* votes log com marcador UTC (votes-utc-YYYY-MM-DD.jsonl) ([#69](https://github.com/Fabiuu/Omni-Day-Trade/issues/69)) ([795bc3b](https://github.com/Fabiuu/Omni-Day-Trade/commit/795bc3b8801404ced0a0dbe17948e117c44bebae))
