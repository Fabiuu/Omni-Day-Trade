# Changelog

## [1.3.6](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.3.5...v1.3.6) (2026-12-29)


### Bug Fixes

* migracao de evidencia orfa expirada nao segura o continuo ([#680](https://github.com/Fabiuu/Omni-Day-Trade/issues/680)) ([6c90a18](https://github.com/Fabiuu/Omni-Day-Trade/commit/6c90a18a11485fa7acb8e13671125e412f984a7a))
* status do painel le cycle-log incremental e cacheia recibos (item 31) ([#681](https://github.com/Fabiuu/Omni-Day-Trade/issues/681)) ([845f9ea](https://github.com/Fabiuu/Omni-Day-Trade/commit/845f9ea5816a442dff9b78f3acc7b41282ea65e1))
* trial de evidencia sem borda aberta nao queima a janela (issue 631) ([#683](https://github.com/Fabiuu/Omni-Day-Trade/issues/683)) ([07e74d4](https://github.com/Fabiuu/Omni-Day-Trade/commit/07e74d40cf5c43d03e352c2a2a7d191646340015))

## [1.3.5](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.3.4...v1.3.5) (2026-12-29)


### Bug Fixes

* deadline do episodio nao pula borda na janela (item 5) ([#676](https://github.com/Fabiuu/Omni-Day-Trade/issues/676)) ([c9412c7](https://github.com/Fabiuu/Omni-Day-Trade/commit/c9412c7375940cd6cbaab54ccc848a48a9ca2579))
* relaunch pos-instalacao dispara a tarefa oficial OmniAppStart ([#678](https://github.com/Fabiuu/Omni-Day-Trade/issues/678)) ([0e2d9f0](https://github.com/Fabiuu/Omni-Day-Trade/commit/0e2d9f00686615c4e2e4cae04fc4efdfd77174ac))

## [1.3.4](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.3.3...v1.3.4) (2026-12-29)


### Bug Fixes

* amostrador grava RAM e CPU por processo ([#671](https://github.com/Fabiuu/Omni-Day-Trade/issues/671)) ([0a6c3c6](https://github.com/Fabiuu/Omni-Day-Trade/commit/0a6c3c6ed4fe2126f0fe3c6f93b83189b592004e))
* nightly aceita buraco de feriado de mercado fechado ([#675](https://github.com/Fabiuu/Omni-Day-Trade/issues/675)) ([dc42a5f](https://github.com/Fabiuu/Omni-Day-Trade/commit/dc42a5f843dadd6a932c79226460e62b0e962843))
* registra borda pendente na espera e fecha grades puladas (item 5) ([#677](https://github.com/Fabiuu/Omni-Day-Trade/issues/677)) ([b18f9c7](https://github.com/Fabiuu/Omni-Day-Trade/commit/b18f9c7ca9eddb74b650338f92a417a12bef242a))

## [1.3.3](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.3.2...v1.3.3) (2026-12-28)


### Bug Fixes

* onda de votacao respeita orcamento minimo por par ([#669](https://github.com/Fabiuu/Omni-Day-Trade/issues/669)) ([1604fcd](https://github.com/Fabiuu/Omni-Day-Trade/commit/1604fcdaed4fdb0062ef243d56a3127622958808))

## [1.3.2](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.3.1...v1.3.2) (2026-12-28)


### Bug Fixes

* relay da bandeja registra falha de publicacao ([#666](https://github.com/Fabiuu/Omni-Day-Trade/issues/666)) ([c60554a](https://github.com/Fabiuu/Omni-Day-Trade/commit/c60554a25f4b9d9c174bad35cd35cc29aa02a2ac))

## [1.3.1](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.3.0...v1.3.1) (2026-12-28)


### Bug Fixes

* guarda PII aceita hash extra em maiusculas ([#664](https://github.com/Fabiuu/Omni-Day-Trade/issues/664)) ([701a3cc](https://github.com/Fabiuu/Omni-Day-Trade/commit/701a3cccf74536a7011b98bad575a1cb4ba9c0b6))

## [1.3.0](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.2.3...v1.3.0) (2026-12-28)


### Features

* amostrador de campo versionado substitui scripts soltos (itens 5, 29 e 31) ([#657](https://github.com/Fabiuu/Omni-Day-Trade/issues/657)) ([922a206](https://github.com/Fabiuu/Omni-Day-Trade/commit/922a20692f39023947078886eb6c7b38b89c0157))


### Bug Fixes

* fecha lacunas do primeiro uso (finalizar, chave LLM, guias) ([#661](https://github.com/Fabiuu/Omni-Day-Trade/issues/661)) ([7d75b69](https://github.com/Fabiuu/Omni-Day-Trade/commit/7d75b699d66557c67940ba9e45690634959fa55e))
* poda tarefas de backup orfas ao registrar a nova (bug 11) ([#658](https://github.com/Fabiuu/Omni-Day-Trade/issues/658)) ([354f015](https://github.com/Fabiuu/Omni-Day-Trade/commit/354f015101d69f9438c903d8a11d6ecc1c93ceda))
* saude dos indices pelo resultado final e calendario orfao fora do painel (bug 14) ([#659](https://github.com/Fabiuu/Omni-Day-Trade/issues/659)) ([666a3c3](https://github.com/Fabiuu/Omni-Day-Trade/commit/666a3c327345d7cb5611dc26f7768a158aa2b59d))

## [1.2.3](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.2.2...v1.2.3) (2026-12-28)


### Bug Fixes

* 429 troca de provedor sem retry com rota seguinte ([#655](https://github.com/Fabiuu/Omni-Day-Trade/issues/655)) ([b3af69a](https://github.com/Fabiuu/Omni-Day-Trade/commit/b3af69a4d8ddc7ecb9cb81ee8b053596d70cc598))
* busca calendario BEA na rota completa (bug 14) ([#653](https://github.com/Fabiuu/Omni-Day-Trade/issues/653)) ([d0025b1](https://github.com/Fabiuu/Omni-Day-Trade/commit/d0025b1ee1032692704fbcc043ab22faf92d6a45))
* congela relogio nos testes de saude das fontes ([#648](https://github.com/Fabiuu/Omni-Day-Trade/issues/648)) ([41ca363](https://github.com/Fabiuu/Omni-Day-Trade/commit/41ca3633a80b9c13c85b527a909904584648e230))
* destino padrao do backup fora do work (bug 11) ([#651](https://github.com/Fabiuu/Omni-Day-Trade/issues/651)) ([ec00525](https://github.com/Fabiuu/Omni-Day-Trade/commit/ec00525dccd1bba9fe2a1044b571b356531b9d67))
* grafico do par exibido, placar e payout no painel local ([#656](https://github.com/Fabiuu/Omni-Day-Trade/issues/656)) ([c04b7c6](https://github.com/Fabiuu/Omni-Day-Trade/commit/c04b7c6c8c5f277404fa02cedb72e80b8ab975ab))
* reconcilia bought_unrecorded conhecido em runtime ([#654](https://github.com/Fabiuu/Omni-Day-Trade/issues/654)) ([0eba421](https://github.com/Fabiuu/Omni-Day-Trade/commit/0eba4210f147904a25c57df015760b3d0f28d7ec))
* usa https no GDELT Events/GKG e nao marca 429 como FALHA (bug 14) ([#650](https://github.com/Fabiuu/Omni-Day-Trade/issues/650)) ([8071815](https://github.com/Fabiuu/Omni-Day-Trade/commit/8071815b8f32764ccfe7e9aaa0320c4d728c5c7e))

## [1.2.2](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.2.1...v1.2.2) (2026-12-24)


### Bug Fixes

* comprime export do painel com gzip (item 31) ([#645](https://github.com/Fabiuu/Omni-Day-Trade/issues/645)) ([fa261a5](https://github.com/Fabiuu/Omni-Day-Trade/commit/fa261a533021daa9b602bab6ea6e1573cc92d922))

## [1.2.1](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.2.0...v1.2.1) (2026-12-24)


### Bug Fixes

* painel segue par ancorado do backend (bug 9) ([#643](https://github.com/Fabiuu/Omni-Day-Trade/issues/643)) ([0936087](https://github.com/Fabiuu/Omni-Day-Trade/commit/0936087d1e653b13ab49b6957eef448e34297957))

## [1.2.0](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.1.8...v1.2.0) (2026-12-24)


### Features

* adiciona classificador de gaps da prova do item 5 ([#640](https://github.com/Fabiuu/Omni-Day-Trade/issues/640)) ([c381c26](https://github.com/Fabiuu/Omni-Day-Trade/commit/c381c26d659998f8ac1a475b7d3fdaef5dd425d8))


### Bug Fixes

* continuo publica quorum_dir da linha de votos (bug 9) ([#641](https://github.com/Fabiuu/Omni-Day-Trade/issues/641)) ([290fb7e](https://github.com/Fabiuu/Omni-Day-Trade/commit/290fb7ebce7cc69978fa9089d319210e31613051))

## [1.1.8](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.1.7...v1.1.8) (2026-12-24)


### Bug Fixes

* painel usa quorum_dir do backend (bug 9) ([#638](https://github.com/Fabiuu/Omni-Day-Trade/issues/638)) ([7460dc3](https://github.com/Fabiuu/Omni-Day-Trade/commit/7460dc330700edd02ea6ffe7f4ca00aad49d5d6e))
* sincroniza versao do instalador com a release (bug 43) ([#637](https://github.com/Fabiuu/Omni-Day-Trade/issues/637)) ([e879def](https://github.com/Fabiuu/Omni-Day-Trade/commit/e879def4f6828759ed3db66ec3ec956c8d8484eb))

## [1.1.7](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.1.6...v1.1.7) (2026-12-24)


### Bug Fixes

* quorum do painel usa limiar de 5 do backend (bug 9) ([#634](https://github.com/Fabiuu/Omni-Day-Trade/issues/634)) ([324fc00](https://github.com/Fabiuu/Omni-Day-Trade/commit/324fc00a8d45f21dd4fc97f1c9955482e7c1eb50))

## [1.1.6](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.1.5...v1.1.6) (2026-12-24)


### Bug Fixes

* migracao em janela fechada sem votos reagenda para a reabertura (issue 631) ([#632](https://github.com/Fabiuu/Omni-Day-Trade/issues/632)) ([36bf119](https://github.com/Fabiuu/Omni-Day-Trade/commit/36bf11910293162d02df495c9d70d33f2ac49607))

## [1.1.5](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.1.4...v1.1.5) (2026-12-23)


### Bug Fixes

* ancora continuo padrao no ultimo ciclo com votos ([#628](https://github.com/Fabiuu/Omni-Day-Trade/issues/628)) ([979d69f](https://github.com/Fabiuu/Omni-Day-Trade/commit/979d69f4622b1e4d71f58cd977be88006738100b))
* reduz RAM do motor com indicadores puros ([#629](https://github.com/Fabiuu/Omni-Day-Trade/issues/629)) ([efac065](https://github.com/Fabiuu/Omni-Day-Trade/commit/efac06549b399a55e8ecb9bbdb8cd168c1f2285c))
* retoma migracao de evidencia apos update por cima ([#626](https://github.com/Fabiuu/Omni-Day-Trade/issues/626)) ([f378ced](https://github.com/Fabiuu/Omni-Day-Trade/commit/f378ced04ba77e15ac20276127e3681ace391029))
* versao 1.1.5 no instalador ([#630](https://github.com/Fabiuu/Omni-Day-Trade/issues/630)) ([b0a7bad](https://github.com/Fabiuu/Omni-Day-Trade/commit/b0a7bad9058178cf4cd3dda23d0674445163d9b3))

## [1.1.4](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.1.3...v1.1.4) (2026-12-23)


### Bug Fixes

* alerta continuo parado e retry de migracao com backoff (bug 37) ([#623](https://github.com/Fabiuu/Omni-Day-Trade/issues/623)) ([b18e92e](https://github.com/Fabiuu/Omni-Day-Trade/commit/b18e92e89c67fa25877fd5a77a83f7ac2aef851d))
* fecha correcoes da migracao e dos itens pendentes ([#619](https://github.com/Fabiuu/Omni-Day-Trade/issues/619)) ([18e6214](https://github.com/Fabiuu/Omni-Day-Trade/commit/18e6214ed8cb9f395646105c1787aa43b9895491))
* migracao fecha na primeira tentativa sem sinal com votos ([#622](https://github.com/Fabiuu/Omni-Day-Trade/issues/622)) ([f4eda5f](https://github.com/Fabiuu/Omni-Day-Trade/commit/f4eda5fd13096ba4e72fc40e86f0d977ce779613))
* versao 1.1.4 no instalador ([#624](https://github.com/Fabiuu/Omni-Day-Trade/issues/624)) ([f55cc70](https://github.com/Fabiuu/Omni-Day-Trade/commit/f55cc709301d4542c4774468d8e590aabd831b58))
* voto ESPERAR observado no painel (bug 9) ([#621](https://github.com/Fabiuu/Omni-Day-Trade/issues/621)) ([b553ea8](https://github.com/Fabiuu/Omni-Day-Trade/commit/b553ea8ccd220c3fbfa64374e069151349537ad2))

## [1.1.3](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.1.2...v1.1.3) (2026-12-23)


### Bug Fixes

* borda-40 onda dos 25 e dispatch imediato (bug 29) ([#611](https://github.com/Fabiuu/Omni-Day-Trade/issues/611)) ([0a630d3](https://github.com/Fabiuu/Omni-Day-Trade/commit/0a630d3be1cafc9b19d7f8ffb7f8ef68edeafbf8))
* corte de 35s relogio Deriv e settle background com limite (bug 33) ([#615](https://github.com/Fabiuu/Omni-Day-Trade/issues/615)) ([fc93ab9](https://github.com/Fabiuu/Omni-Day-Trade/commit/fc93ab920878c0cf43098b2521a2708671b1cfb1))
* deadline duro de 40s no ciclo do candle (bug 24) ([#607](https://github.com/Fabiuu/Omni-Day-Trade/issues/607)) ([8481d4e](https://github.com/Fabiuu/Omni-Day-Trade/commit/8481d4e53b4c47c04613c20f07fa86351720f552))
* deadline global 40s onda unica e profiling do ciclo (bug 25) ([#608](https://github.com/Fabiuu/Omni-Day-Trade/issues/608)) ([2e9352e](https://github.com/Fabiuu/Omni-Day-Trade/commit/2e9352eac43f1ace9075b7bc0652a91e8f40b2f2))
* distribui agentes por provedor saudavel e tokei calendario vira aviso em DEMO (bugs 26 e 27) ([#609](https://github.com/Fabiuu/Omni-Day-Trade/issues/609)) ([a5f57ce](https://github.com/Fabiuu/Omni-Day-Trade/commit/a5f57cee49bbd256f01e1ccb9bb6712c15a56c94))
* grava voto da onda no banco via fila writer (bug 31) ([#613](https://github.com/Fabiuu/Omni-Day-Trade/issues/613)) ([c0d89f4](https://github.com/Fabiuu/Omni-Day-Trade/commit/c0d89f47082edaec5b30c430cbf5bf3677c4bb89))
* grava voto late e coleta na borda-40 (bug 35) ([#617](https://github.com/Fabiuu/Omni-Day-Trade/issues/617)) ([6a7beb9](https://github.com/Fabiuu/Omni-Day-Trade/commit/6a7beb938bcd62bdbb277077023caa9d3d6bf3ce))
* instalador relanca o app e espera o painel (bug 34) ([#616](https://github.com/Fabiuu/Omni-Day-Trade/issues/616)) ([6ed95c1](https://github.com/Fabiuu/Omni-Day-Trade/commit/6ed95c13b26735d3d93cd8518bdc381fa044b693))
* migracao automatica de evidencia e watchdog da bandeja (bugs 17 e 18) ([#603](https://github.com/Fabiuu/Omni-Day-Trade/issues/603)) ([457e305](https://github.com/Fabiuu/Omni-Day-Trade/commit/457e30555b1baefbed86ef4cea5bcea6c39bbba6))
* painel mostra ultimo ciclo real e tempos de coleta/deadline (bug 28) ([#610](https://github.com/Fabiuu/Omni-Day-Trade/issues/610)) ([5bff028](https://github.com/Fabiuu/Omni-Day-Trade/commit/5bff028d4cddcfcb9d0d8d339c6413dbcba9e713))
* parciais 8-14, bug 9 cota do continuo e bug 19 setup ([#604](https://github.com/Fabiuu/Omni-Day-Trade/issues/604)) ([77537be](https://github.com/Fabiuu/Omni-Day-Trade/commit/77537be9a572e7fe145dd64553d79e3c6710e427))
* quorum de 5 direcionais e fallback sem ordem (bug 32) ([#614](https://github.com/Fabiuu/Omni-Day-Trade/issues/614)) ([dcb562e](https://github.com/Fabiuu/Omni-Day-Trade/commit/dcb562e3e3d49aefcd023ca094b05a5864c5f1b9))
* reaproveita evidencia valida no update (bug 20) ([#605](https://github.com/Fabiuu/Omni-Day-Trade/issues/605)) ([ae5d58f](https://github.com/Fabiuu/Omni-Day-Trade/commit/ae5d58f48b57c5a55e9e9e5f56ee2ec2a755c06e))
* timer da borda-40 nao cancela consumo e painel mostra migracao (bug 30) ([#612](https://github.com/Fabiuu/Omni-Day-Trade/issues/612)) ([76ccd97](https://github.com/Fabiuu/Omni-Day-Trade/commit/76ccd97b97f0989817563e1629a7e25885370645))
* versao 1.1.2 no instalador ([#601](https://github.com/Fabiuu/Omni-Day-Trade/issues/601)) ([c9f14ae](https://github.com/Fabiuu/Omni-Day-Trade/commit/c9f14ae13b1deb8c85dd1a2c95a6da282800decf))
* versao 1.1.3 no instalador ([#618](https://github.com/Fabiuu/Omni-Day-Trade/issues/618)) ([7574c3c](https://github.com/Fabiuu/Omni-Day-Trade/commit/7574c3cac47555ef82d66cb31a433fcb31eb2a7c))
* votacao cabe na janela, banco_sujo e trial curto (bugs 21 a 23) ([#606](https://github.com/Fabiuu/Omni-Day-Trade/issues/606)) ([4756ad1](https://github.com/Fabiuu/Omni-Day-Trade/commit/4756ad17928b72ca600b0e0c3e4895eaaf51a743))

## [1.1.2](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.1.1...v1.1.2) (2026-12-22)


### Bug Fixes

* gera evidencia dry do universo completo no app instalado (bug 7) ([#599](https://github.com/Fabiuu/Omni-Day-Trade/issues/599)) ([8d179b1](https://github.com/Fabiuu/Omni-Day-Trade/commit/8d179b1c7281fedf50d4382702d307c417033d48))
* janela unica do painel e setup limpa codigo no update (bugs 6 e 7) ([#596](https://github.com/Fabiuu/Omni-Day-Trade/issues/596)) ([a592e0a](https://github.com/Fabiuu/Omni-Day-Trade/commit/a592e0a990e8496bde510e4b2134ad3d801880e2))
* migracao segura e bugs 8 a 16 da auditoria ([#600](https://github.com/Fabiuu/Omni-Day-Trade/issues/600)) ([eb47e5e](https://github.com/Fabiuu/Omni-Day-Trade/commit/eb47e5e4f0edf10f80f0942a27d5c51c4c172bf2))

## [1.1.1](https://github.com/Fabiuu/Omni-Day-Trade/compare/v1.1.0...v1.1.1) (2026-12-22)


### Bug Fixes

* isola par com lacuna no nightly ([#593](https://github.com/Fabiuu/Omni-Day-Trade/issues/593)) ([3146d32](https://github.com/Fabiuu/Omni-Day-Trade/commit/3146d32ba184301912347810ff7e527ef6b07723))
* serve /config do export e marca Drive conectado ([#595](https://github.com/Fabiuu/Omni-Day-Trade/issues/595)) ([16e43df](https://github.com/Fabiuu/Omni-Day-Trade/commit/16e43dfdff38179117edb2af4200769153fe69f8))

## 1.1.0 (2026-12-21)


### Features

* **#96:** runner de migracao PRAGMA user_version no connect() (NAO mergear sem OK do dono) ([#103](https://github.com/Fabiuu/Omni-Day-Trade/issues/103)) ([13e3e2f](https://github.com/Fabiuu/Omni-Day-Trade/commit/13e3e2f62bd0860db0597d4c8a2d955dc94468e5))
* 11 agentes votam CALL/PUT/ESPERAR na frente 1 ([#580](https://github.com/Fabiuu/Omni-Day-Trade/issues/580)) ([f794db1](https://github.com/Fabiuu/Omni-Day-Trade/commit/f794db1c8c52dfaa81bfb9b2057b55ae0131b261))
* **70:** fatia 2a - primitivas de reconciliacao pos-perda de recibo ([#75](https://github.com/Fabiuu/Omni-Day-Trade/issues/75)) ([701543c](https://github.com/Fabiuu/Omni-Day-Trade/commit/701543c8fb19de0a5de5ed0cd1eafb166594ca4c))
* adiciona migracao do historico 1.0.0 para 1.1.0 ([b439319](https://github.com/Fabiuu/Omni-Day-Trade/commit/b439319c4acb1e4da8944c926f5ac4f8767327f3))
* adiciona migracao do historico 1.0.0 para 1.1.0 ([b54abde](https://github.com/Fabiuu/Omni-Day-Trade/commit/b54abdef73cac14d886dd7b0837af4549755e9d5))
* adiciona schemas versionados para todos os coletores do inventário ([#53](https://github.com/Fabiuu/Omni-Day-Trade/issues/53)) ([435a24b](https://github.com/Fabiuu/Omni-Day-Trade/commit/435a24b1041ea8c0c0e19d24418bbf7524670abe))
* analise continua fora da borda com scheduler escalonado, cache e cota ([#579](https://github.com/Fabiuu/Omni-Day-Trade/issues/579)) ([e8a075d](https://github.com/Fabiuu/Omni-Day-Trade/commit/e8a075d5d3179444125f946b8df61fc0c49f19f1))
* aprender por par e horario sem banir por falta de amostra (itens 3+10) ([#203](https://github.com/Fabiuu/Omni-Day-Trade/issues/203)) ([de0adb4](https://github.com/Fabiuu/Omni-Day-Trade/commit/de0adb4109f3402e89c3a88b16ce9a4f0404366d))
* assistente de primeira vez visivel na tela principal ([#505](https://github.com/Fabiuu/Omni-Day-Trade/issues/505)) ([a258ba4](https://github.com/Fabiuu/Omni-Day-Trade/commit/a258ba445e89b25cfcac53fec790c9d6d078cac6))
* atualizacao 1 clique com botao no painel ([#506](https://github.com/Fabiuu/Omni-Day-Trade/issues/506)) ([7fb3281](https://github.com/Fabiuu/Omni-Day-Trade/commit/7fb328182caad318e522f1fd80918e8bf6a1f24b))
* backtest offline M15 com download de candles da Deriv (item 4) ([#217](https://github.com/Fabiuu/Omni-Day-Trade/issues/217)) ([aa849d2](https://github.com/Fabiuu/Omni-Day-Trade/commit/aa849d2009fd54298a9f866634e4f870be4373a5))
* ciclo noturno completo com agenda, prova walk-forward e troca automatica (issue 342) ([#501](https://github.com/Fabiuu/Omni-Day-Trade/issues/501)) ([0b406a4](https://github.com/Fabiuu/Omni-Day-Trade/commit/0b406a4a753c85dab9f19a9630962183af73e92b))
* coleta paralela top-N da borda e reconciliacao da longa DEMO ([#498](https://github.com/Fabiuu/Omni-Day-Trade/issues/498)) ([8cc73b3](https://github.com/Fabiuu/Omni-Day-Trade/commit/8cc73b32352af6239e3ea9d6924cfda5d20667d4))
* compra continua fora da borda no vivo com tail desamarrado (item 2) ([#584](https://github.com/Fabiuu/Omni-Day-Trade/issues/584)) ([974de6b](https://github.com/Fabiuu/Omni-Day-Trade/commit/974de6b0f5dd08b38c7cda8f7c6707fef505bb11))
* confianca exigida pelo payout (item 6, fase verificacao, sem wiring) ([#141](https://github.com/Fabiuu/Omni-Day-Trade/issues/141)) ([0dea135](https://github.com/Fabiuu/Omni-Day-Trade/commit/0dea135103bbf02d09ca0a3668b9dc47dd130df6))
* consolida retreino cronologico por bucket mensal (item 26) ([#399](https://github.com/Fabiuu/Omni-Day-Trade/issues/399)) ([001097b](https://github.com/Fabiuu/Omni-Day-Trade/commit/001097b029fa70e3b9045022c701417207809570))
* conta parse invalido por provedor/modelo no painel ([df0826c](https://github.com/Fabiuu/Omni-Day-Trade/commit/df0826c933809a65c641e8cad9dced89a1400355))
* conta parse invalido por provedor/modelo no painel ([86aacf3](https://github.com/Fabiuu/Omni-Day-Trade/commit/86aacf3293521a70a7f7f950dba0e2fd61116807))
* **demo:** diagnosticar comparação em sombra sem ativar o modelo ([#345](https://github.com/Fabiuu/Omni-Day-Trade/issues/345)) ([107bbc6](https://github.com/Fabiuu/Omni-Day-Trade/commit/107bbc69169004f331d6bfe983f9b275a194aaab))
* **demo:** relay publica licoes do ciclo noturno no odt_status ([#340](https://github.com/Fabiuu/Omni-Day-Trade/issues/340)) ([ae94499](https://github.com/Fabiuu/Omni-Day-Trade/commit/ae944998dec9c63df5cdba18d69d0919670c22a1))
* **demo:** relay publica versão, prova e troca do cérebro do ciclo noturno ([#350](https://github.com/Fabiuu/Omni-Day-Trade/issues/350)) ([95587e0](https://github.com/Fabiuu/Omni-Day-Trade/commit/95587e02360668b5e0bcaae80a5690787dca01b4))
* **demo:** train nightly shadow candidate and define motor contract ([#342](https://github.com/Fabiuu/Omni-Day-Trade/issues/342)) ([80e2a6a](https://github.com/Fabiuu/Omni-Day-Trade/commit/80e2a6aa23d4e84ae64a8a7ac2e6fa5250d8999c))
* deriva loginid DEMO do token em tempo de execucao ([#193](https://github.com/Fabiuu/Omni-Day-Trade/issues/193)) ([41a0d0e](https://github.com/Fabiuu/Omni-Day-Trade/commit/41a0d0e89c32dbdd86f19e2649f55a05bdb4f994))
* ECE/Brier por faixa e aviso de amostra minima no item 12 ([#377](https://github.com/Fabiuu/Omni-Day-Trade/issues/377)) ([b9036f1](https://github.com/Fabiuu/Omni-Day-Trade/commit/b9036f1da86ca5d1c22ddb5f17e0707ae9c53a04))
* empilha mesma direcao no mesmo par, oposta bloqueia ([#522](https://github.com/Fabiuu/Omni-Day-Trade/issues/522)) ([9bdbeb4](https://github.com/Fabiuu/Omni-Day-Trade/commit/9bdbeb4799eec0a378cffd718f2c2fa3231a7d38))
* envia e valida origem propria do limite no painel (item 9, [#228](https://github.com/Fabiuu/Omni-Day-Trade/issues/228)) ([68f14c3](https://github.com/Fabiuu/Omni-Day-Trade/commit/68f14c344dd33d794a8e3d2706ba87d2289b0e9f))
* envia e valida origem propria do limite no painel (item 9, [#228](https://github.com/Fabiuu/Omni-Day-Trade/issues/228)) ([225df6d](https://github.com/Fabiuu/Omni-Day-Trade/commit/225df6d1966b4e9b2019eff1e543959af3b9764e))
* estabilidade da calibracao confianca x acerto ligada no motor (item 12) ([#205](https://github.com/Fabiuu/Omni-Day-Trade/issues/205)) ([9c8de9a](https://github.com/Fabiuu/Omni-Day-Trade/commit/9c8de9aa12bc42e8731ffd797fd5943f374ded98))
* estado de rede do launcher no state.json + relay (follow-up da [#295](https://github.com/Fabiuu/Omni-Day-Trade/issues/295)) ([#312](https://github.com/Fabiuu/Omni-Day-Trade/issues/312)) ([5998978](https://github.com/Fabiuu/Omni-Day-Trade/commit/5998978c7f530f1bc26215bf60043c5dc7d9090e))
* exibe amostra insuficiente por faixa no painel ([#397](https://github.com/Fabiuu/Omni-Day-Trade/issues/397)) ([28bb176](https://github.com/Fabiuu/Omni-Day-Trade/commit/28bb176810fab60cb2707493a6a37f5b8bd0a90b))
* exibe estabilidade da calibracao no painel (item 12) ([#301](https://github.com/Fabiuu/Omni-Day-Trade/issues/301)) ([f58335c](https://github.com/Fabiuu/Omni-Day-Trade/commit/f58335ccac429821633a8a8c0904f4e5fc9b6b93))
* exibe latencia do caminho de compra no painel (item 13) ([#299](https://github.com/Fabiuu/Omni-Day-Trade/issues/299)) ([10c6250](https://github.com/Fabiuu/Omni-Day-Trade/commit/10c625048ffc35ab5e1ae128e7f4726a051836c9))
* exibe saude das fontes no painel (item 36) ([#305](https://github.com/Fabiuu/Omni-Day-Trade/issues/305)) ([2f43bb1](https://github.com/Fabiuu/Omni-Day-Trade/commit/2f43bb111b6d740140ff13aa99216fe3258cc65b))
* exportar/importar configuracao com cofre cifrado por senha ([#540](https://github.com/Fabiuu/Omni-Day-Trade/issues/540)) ([6a21b84](https://github.com/Fabiuu/Omni-Day-Trade/commit/6a21b845e8bc8798e90f2dac317ed59f68b042d6))
* exposicao por moeda no relay e toggle no painel (item 16) ([#201](https://github.com/Fabiuu/Omni-Day-Trade/issues/201)) ([d980b77](https://github.com/Fabiuu/Omni-Day-Trade/commit/d980b77163b0d78e28e501ba3797b0ae877dab4d))
* fail-safe do toggle vol extrema e update otimista com rollback ([#308](https://github.com/Fabiuu/Omni-Day-Trade/issues/308)) ([61ab911](https://github.com/Fabiuu/Omni-Day-Trade/commit/61ab91153a0a5dc148db9f3c6cae34bfe6ac4175))
* **fase0 F3:** criterio puro de desligamento de flag (sem wiring) ([#99](https://github.com/Fabiuu/Omni-Day-Trade/issues/99)) ([7ebd64b](https://github.com/Fabiuu/Omni-Day-Trade/commit/7ebd64b346375aab5f3505761d92fecb2d3ea7aa))
* **fase0:** medidor de acerto por segmento + flags por episodio (readonly, fail-closed) ([#85](https://github.com/Fabiuu/Omni-Day-Trade/issues/85)) ([c084c2a](https://github.com/Fabiuu/Omni-Day-Trade/commit/c084c2af6262eacda352f931f144d12264ffd068))
* feed publico cobre os 25 pares do universo do motor ([#8](https://github.com/Fabiuu/Omni-Day-Trade/issues/8) pre-requisito, fatia sem DDL) ([#71](https://github.com/Fabiuu/Omni-Day-Trade/issues/71)) ([f245680](https://github.com/Fabiuu/Omni-Day-Trade/commit/f24568035c76a22bad12f79f926100a6fae47dbb))
* frente 4+7 ([#432](https://github.com/Fabiuu/Omni-Day-Trade/issues/432) [#372](https://github.com/Fabiuu/Omni-Day-Trade/issues/372) [#35](https://github.com/Fabiuu/Omni-Day-Trade/issues/35) [#8](https://github.com/Fabiuu/Omni-Day-Trade/issues/8) [#59](https://github.com/Fabiuu/Omni-Day-Trade/issues/59) [#61](https://github.com/Fabiuu/Omni-Day-Trade/issues/61) [#63](https://github.com/Fabiuu/Omni-Day-Trade/issues/63) + pos-35 blocos 2-8) ([#578](https://github.com/Fabiuu/Omni-Day-Trade/issues/578)) ([02d4cd2](https://github.com/Fabiuu/Omni-Day-Trade/commit/02d4cd2928a563416baed6f54599560df9c0af94))
* frentes 5/6 opt-in (quorum e Kelly desligados de fabrica) e login magic link ([#577](https://github.com/Fabiuu/Omni-Day-Trade/issues/577)) ([255cc14](https://github.com/Fabiuu/Omni-Day-Trade/commit/255cc145660dfff5a530607cd934aed459cd2ac8))
* gate Kelly do runner com 200 ops e breakeven (issue 61) ([#557](https://github.com/Fabiuu/Omni-Day-Trade/issues/557)) ([f1234e1](https://github.com/Fabiuu/Omni-Day-Trade/commit/f1234e1de1273e5951f116bae3617c5eda3ba9ac))
* gera offline o snapshot e manifesto do item 2 ([#430](https://github.com/Fabiuu/Omni-Day-Trade/issues/430)) ([7ce8983](https://github.com/Fabiuu/Omni-Day-Trade/commit/7ce8983ec2ab9c18282da5446d7e26d5991e7012))
* groq free volta ao roteamento como fallback (item 418 revogado) ([#536](https://github.com/Fabiuu/Omni-Day-Trade/issues/536)) ([e1f7a38](https://github.com/Fabiuu/Omni-Day-Trade/commit/e1f7a385f37349a4863e7d038cac7431ec953556))
* guard de nodeids (baseline + script + teste do script) ([#321](https://github.com/Fabiuu/Omni-Day-Trade/issues/321)) ([6e3bcbc](https://github.com/Fabiuu/Omni-Day-Trade/commit/6e3bcbca35aede83cc3e86d4ec52e159715ee40d))
* guardas estaticas do full no pre_pr (ordem registrada 03/12) ([#142](https://github.com/Fabiuu/Omni-Day-Trade/issues/142)) ([e72f7f5](https://github.com/Fabiuu/Omni-Day-Trade/commit/e72f7f53b386bb3dbe621781ff79405d9e0b5cc9))
* harness da prova do item 29 (24/7) ([#197](https://github.com/Fabiuu/Omni-Day-Trade/issues/197)) ([2c6e152](https://github.com/Fabiuu/Omni-Day-Trade/commit/2c6e152d89fa32647ff6e1df729daa370b155f65))
* i18n PT/EN/ES na UI do painel (etapa 2) ([#502](https://github.com/Fabiuu/Omni-Day-Trade/issues/502)) ([d59d98a](https://github.com/Fabiuu/Omni-Day-Trade/commit/d59d98a89c3b382757240acbced6306efb41a681))
* issues restantes 432/372/63/59/8 - medicao offline e superficies vivas nos 25 ([#585](https://github.com/Fabiuu/Omni-Day-Trade/issues/585)) ([9639730](https://github.com/Fabiuu/Omni-Day-Trade/commit/9639730ad8f01885a28d1c40a6ef35f70b063496))
* item 17 patch 2 — regime do ciclo no cycle-log (só observabilidade) ([#311](https://github.com/Fabiuu/Omni-Day-Trade/issues/311)) ([4618fee](https://github.com/Fabiuu/Omni-Day-Trade/commit/4618fee9c7242f640d70b581fe5bfe8f713951b3))
* latencia da compra (p50/p95 por etapa + alerta) no status do relay (item 13 fase A) ([#140](https://github.com/Fabiuu/Omni-Day-Trade/issues/140)) ([1b11295](https://github.com/Fabiuu/Omni-Day-Trade/commit/1b11295e2b53f073cf2f86364218fd3f3f549b8e))
* liga 5 flags no perfil de fabrica e DAX via Yahoo ([#520](https://github.com/Fabiuu/Omni-Day-Trade/issues/520)) ([ad07a42](https://github.com/Fabiuu/Omni-Day-Trade/commit/ad07a42663dbdb799185cc25f279daac1d0c4cb3))
* liga analise continua no runner com staging fora da borda (frente 2, empilhada na [#579](https://github.com/Fabiuu/Omni-Day-Trade/issues/579)) ([#582](https://github.com/Fabiuu/Omni-Day-Trade/issues/582)) ([b80f874](https://github.com/Fabiuu/Omni-Day-Trade/commit/b80f8740f1f723c87af44e2507b6705c711c996e))
* liga memory consolidation no ciclo noturno (issue 342) ([#507](https://github.com/Fabiuu/Omni-Day-Trade/issues/507)) ([da56fef](https://github.com/Fabiuu/Omni-Day-Trade/commit/da56feff7125ee805e4180ce2764ff1ae60dc91a))
* liga memory_capacity e memory_archive_index no ciclo noturno (lote C) ([#527](https://github.com/Fabiuu/Omni-Day-Trade/issues/527)) ([22ab71e](https://github.com/Fabiuu/Omni-Day-Trade/commit/22ab71e95e79f4062fb2bc309e06d0d0ded62515))
* liga os seis indices juntos no risk-on/off ([#508](https://github.com/Fabiuu/Omni-Day-Trade/issues/508)) ([39d754a](https://github.com/Fabiuu/Omni-Day-Trade/commit/39d754a575dd38ae4712c1ed3c7fa905c335ca44))
* liga rss_connector e modulos de medicao parados (etapa 3) ([#503](https://github.com/Fabiuu/Omni-Day-Trade/issues/503)) ([de112d2](https://github.com/Fabiuu/Omni-Day-Trade/commit/de112d2770a9a62f6e935b21eff70b5951395aaa))
* liga selecao EV 15min no dispatch multi (issue 61) ([#564](https://github.com/Fabiuu/Omni-Day-Trade/issues/564)) ([4ef89a6](https://github.com/Fabiuu/Omni-Day-Trade/commit/4ef89a69953d2923dffe74aee0d11717a5372192))
* liga setup_checks e first_use_flow no primeiro uso (lote A) ([#525](https://github.com/Fabiuu/Omni-Day-Trade/issues/525)) ([0a7735a](https://github.com/Fabiuu/Omni-Day-Trade/commit/0a7735a913eaf56d54d9f3f80d9424270569cc0e))
* liga speech_balloons em GET /live (lote B) ([#526](https://github.com/Fabiuu/Omni-Day-Trade/issues/526)) ([b4db24e](https://github.com/Fabiuu/Omni-Day-Trade/commit/b4db24e06cfead1d8ecc5fe8b9880398e1e10b69))
* liga toggle 'Remover entradas forçadas' ao motor (item 32) ([#298](https://github.com/Fabiuu/Omni-Day-Trade/issues/298)) ([b989ccc](https://github.com/Fabiuu/Omni-Day-Trade/commit/b989ccc859388194e144335780672008f405d0f5))
* liga votacao paralela da borda no pipeline (item 1) ([#512](https://github.com/Fabiuu/Omni-Day-Trade/issues/512)) ([d95d55b](https://github.com/Fabiuu/Omni-Day-Trade/commit/d95d55b9425104ceec549e62a26879ae22909581))
* limite de perda editavel na engrenagem local (issue 65) ([#553](https://github.com/Fabiuu/Omni-Day-Trade/issues/553)) ([e0393d3](https://github.com/Fabiuu/Omni-Day-Trade/commit/e0393d30578ff57491cba2e347d55339eedd21e9))
* medicao do payout do sinal, cotado vs usado, sem bloqueio (item 11, ordem registrada 03/12) ([#145](https://github.com/Fabiuu/Omni-Day-Trade/issues/145)) ([ef8e191](https://github.com/Fabiuu/Omni-Day-Trade/commit/ef8e1914fac3f8e89436b4e15e27e77fc678006d))
* medidor de acerto ON no fechamento de episodio DEMO (item A lote 1) ([#136](https://github.com/Fabiuu/Omni-Day-Trade/issues/136)) ([0035bcd](https://github.com/Fabiuu/Omni-Day-Trade/commit/0035bcd7d85807387380b4087e6fdbc264f5b99b))
* mercado lateral manda sinal fraco para sombra (item 14) ([#206](https://github.com/Fabiuu/Omni-Day-Trade/issues/206)) ([374cfbe](https://github.com/Fabiuu/Omni-Day-Trade/commit/374cfbead3aa2a214dfca5de0b5360aa24cdec9a))
* mostra estado de rede do launcher no painel ([#295](https://github.com/Fabiuu/Omni-Day-Trade/issues/295)) ([b5e62e6](https://github.com/Fabiuu/Omni-Day-Trade/commit/b5e62e6efc78ee66cd1693e91891635d0114a624))
* mostra motivo cru e horario do HALT no painel ([#313](https://github.com/Fabiuu/Omni-Day-Trade/issues/313)) ([64649df](https://github.com/Fabiuu/Omni-Day-Trade/commit/64649dffedc6ebd095df9220f3d7b1f97e300c77))
* multiplicador por par via evidence_scorecard (item 5) ([#204](https://github.com/Fabiuu/Omni-Day-Trade/issues/204)) ([deb781a](https://github.com/Fabiuu/Omni-Day-Trade/commit/deb781a6b857af5776d36fa22c09f3c0501aeae2))
* **multiround:** failover de cadeia + ABSTAIN no JSONL (closes [#270](https://github.com/Fabiuu/Omni-Day-Trade/issues/270)) ([7f8c1df](https://github.com/Fabiuu/Omni-Day-Trade/commit/7f8c1dfc76a6eebe683ac36024444a0ea5b5c7a8))
* **news:** cadeia LLM propria do analyst_news com failover e invalid_parse (closes [#275](https://github.com/Fabiuu/Omni-Day-Trade/issues/275)) ([76a20ed](https://github.com/Fabiuu/Omni-Day-Trade/commit/76a20edf3c04dd35a7e04cd22e7441ddb50d2ccf))
* painel com fonte=relay pula rotas PC-locais (history/candles/backup) ([#183](https://github.com/Fabiuu/Omni-Day-Trade/issues/183)) ([339b71f](https://github.com/Fabiuu/Omni-Day-Trade/commit/339b71f5f728e7d0969bb79423b3216f241cc475))
* painel do ciclo noturno — lições ([#351](https://github.com/Fabiuu/Omni-Day-Trade/issues/351)) ([05041a6](https://github.com/Fabiuu/Omni-Day-Trade/commit/05041a6f5a65e76eb42180e9fd104465c9c37626))
* painel do ciclo noturno — versão/prova/troca do cérebro ([#349](https://github.com/Fabiuu/Omni-Day-Trade/issues/349)) ([a63f0c8](https://github.com/Fabiuu/Omni-Day-Trade/commit/a63f0c839458853630b1b82901c49725c5a76b1b))
* paraleliza coleta e votacao multi-par da borda ([#533](https://github.com/Fabiuu/Omni-Day-Trade/issues/533)) ([9729730](https://github.com/Fabiuu/Omni-Day-Trade/commit/97297305a3477ecc36c0c88b1efb1ee26899b83a))
* parar o DEMO apos 3 recusas seguidas de stake (item 1c) ([#207](https://github.com/Fabiuu/Omni-Day-Trade/issues/207)) ([50868df](https://github.com/Fabiuu/Omni-Day-Trade/commit/50868df9b34b3b810cacefa5a7ec7f5cd495da23))
* pipeline automatico do instalador com gate front-novo (T10) ([#195](https://github.com/Fabiuu/Omni-Day-Trade/issues/195)) ([19e1a4e](https://github.com/Fabiuu/Omni-Day-Trade/commit/19e1a4ebab9326093da55363ee5335262a987f3a))
* primeira abertura sem dependencia de contas alheias ([#538](https://github.com/Fabiuu/Omni-Day-Trade/issues/538)) ([9810cc3](https://github.com/Fabiuu/Omni-Day-Trade/commit/9810cc307f7695fb6d4940b75350854b4695304b))
* prova de migracao sem perda do item 34 (dry A-&gt;B + rollback) ([#199](https://github.com/Fabiuu/Omni-Day-Trade/issues/199)) ([ddbb58e](https://github.com/Fabiuu/Omni-Day-Trade/commit/ddbb58e6d4985118e985314fb7f21c518eefd5a2))
* regime de mercado ajusta pesos por media geometrica (item 17) ([#212](https://github.com/Fabiuu/Omni-Day-Trade/issues/212)) ([bf6d871](https://github.com/Fabiuu/Omni-Day-Trade/commit/bf6d871712daa401a01e5f73d3898c7ceafa1506))
* registra placar de votos por direcao na auditoria ([#574](https://github.com/Fabiuu/Omni-Day-Trade/issues/574)) ([7181aa0](https://github.com/Fabiuu/Omni-Day-Trade/commit/7181aa07d577699126c7009992f6cd78e7579ad7))
* registra sombra contrafactual do tecnico na auditoria ([#575](https://github.com/Fabiuu/Omni-Day-Trade/issues/575)) ([d60f338](https://github.com/Fabiuu/Omni-Day-Trade/commit/d60f33886d90900b3a110828a21e93f255afdc20))
* registro auditavel por decisao da borda (itens 6, 9, 12 e 17) ([#566](https://github.com/Fabiuu/Omni-Day-Trade/issues/566)) ([3365591](https://github.com/Fabiuu/Omni-Day-Trade/commit/336559133443dbe83a7dc46fd056513ff5d5c8d1))
* regra 20 vira chave desligada por padrao na engrenagem ([#532](https://github.com/Fabiuu/Omni-Day-Trade/issues/532)) ([2ee73c4](https://github.com/Fabiuu/Omni-Day-Trade/commit/2ee73c4ad5b565acaa6294c919cb2d77dfadf86a))
* relatorio acerto vs breakeven por payout, par e hora (item 24) ([#315](https://github.com/Fabiuu/Omni-Day-Trade/issues/315)) ([79bca71](https://github.com/Fabiuu/Omni-Day-Trade/commit/79bca710abebca5ca58ac6d4d0dbfa99496c4b23))
* relatório offline por par, hora, direção e agente (item 2) ([#202](https://github.com/Fabiuu/Omni-Day-Trade/issues/202)) ([c7879b7](https://github.com/Fabiuu/Omni-Day-Trade/commit/c7879b763dc3f1c30da4e8205b72590792734091))
* remove teto global de posicoes abertas (maximo 1 por par) ([#517](https://github.com/Fabiuu/Omni-Day-Trade/issues/517)) ([773d084](https://github.com/Fabiuu/Omni-Day-Trade/commit/773d084aa190c9711df8adb1133df406c02af313))
* remove teto max_pares por janela (universo inteiro, 1 por par) ([#518](https://github.com/Fabiuu/Omni-Day-Trade/issues/518)) ([2e56ce4](https://github.com/Fabiuu/Omni-Day-Trade/commit/2e56ce43a0a14d7bcecc4b09ce02745253b89db1))
* renderiza ABSTAIN com motivo no voto do agente no painel ([#286](https://github.com/Fabiuu/Omni-Day-Trade/issues/286)) ([70e6d40](https://github.com/Fabiuu/Omni-Day-Trade/commit/70e6d4060f5ecaecc387def7c9a83b847d3f8f51))
* renderiza recortes do item 2 no painel (par/hora/direcao/agente) ([#285](https://github.com/Fabiuu/Omni-Day-Trade/issues/285)) ([ceb5e58](https://github.com/Fabiuu/Omni-Day-Trade/commit/ceb5e584f87aa06d9983196d3835052c0133d296))
* replay deterministico de decisoes rotuladas (issue 63) ([#559](https://github.com/Fabiuu/Omni-Day-Trade/issues/559)) ([8aefbf9](https://github.com/Fabiuu/Omni-Day-Trade/commit/8aefbf9793852f8d4dc5a0e4ad769001ee85a2ea))
* retreino cronologico offline por blocos, versionado (item 26) ([#319](https://github.com/Fabiuu/Omni-Day-Trade/issues/319)) ([e1e9806](https://github.com/Fabiuu/Omni-Day-Trade/commit/e1e980680040814eff02d5d6cf02731538b470fa))
* revisao semanal de domingo in-app no ciclo DEMO (item C) ([#139](https://github.com/Fabiuu/Omni-Day-Trade/issues/139)) ([1ac6b30](https://github.com/Fabiuu/Omni-Day-Trade/commit/1ac6b3048050e47efed6c1392f106712c9132bab))
* roteia respostas WS por req_id na sessao DEMO (issue 241) ([#547](https://github.com/Fabiuu/Omni-Day-Trade/issues/547)) ([6a3730d](https://github.com/Fabiuu/Omni-Day-Trade/commit/6a3730d5a9b16430f64e71f0f4181d55ee8b3df2))
* selecao pura de contrato 15min por EV (issue 61) ([#560](https://github.com/Fabiuu/Omni-Day-Trade/issues/560)) ([a710eaf](https://github.com/Fabiuu/Omni-Day-Trade/commit/a710eaf68920c83d45a6690a5e1226ff57a922ad))
* sem limite de operacoes simultaneas em qualquer direcao ([#571](https://github.com/Fabiuu/Omni-Day-Trade/issues/571)) ([a4900ec](https://github.com/Fabiuu/Omni-Day-Trade/commit/a4900ec4a4eaffa4f3c2244ed948ca1c6ecd61c4))
* sem quorum nao opera, vai pra sombra medida ([#573](https://github.com/Fabiuu/Omni-Day-Trade/issues/573)) ([24905d2](https://github.com/Fabiuu/Omni-Day-Trade/commit/24905d2b1f9d301e90de79c5cd3e2c3442414872))
* sinaliza amostra insuficiente por faixa no relatório ([#395](https://github.com/Fabiuu/Omni-Day-Trade/issues/395)) ([8c51a5c](https://github.com/Fabiuu/Omni-Day-Trade/commit/8c51a5c777c78f99a3e67827e463b35ccf4c71c1))
* **storage:** migracao v3 abstain/abstain_reason em votes + persist do painel com fallback pre-v3 (issue [#270](https://github.com/Fabiuu/Omni-Day-Trade/issues/270)) ([#279](https://github.com/Fabiuu/Omni-Day-Trade/issues/279)) ([de06c12](https://github.com/Fabiuu/Omni-Day-Trade/commit/de06c12b9f9896866136360502e160cefb7b72a1))
* toggle volatilidade extrema na sombra no painel (item 21) ([#302](https://github.com/Fabiuu/Omni-Day-Trade/issues/302)) ([0742470](https://github.com/Fabiuu/Omni-Day-Trade/commit/07424705500671077d4e5bde3b843870e21def3d))
* votacao LLM multi-par em paralelo na borda (item 1) ([#500](https://github.com/Fabiuu/Omni-Day-Trade/issues/500)) ([3d7d740](https://github.com/Fabiuu/Omni-Day-Trade/commit/3d7d7409e67ecf33f2f99af29aeab5765d74d97e))
* voto real do debate multi-rodada no forex e no legado ([#509](https://github.com/Fabiuu/Omni-Day-Trade/issues/509)) ([060d945](https://github.com/Fabiuu/Omni-Day-Trade/commit/060d945dc22017f07b13074f8e4dcaeb3fbc3f43))
* walk-forward mensal sem vazamento (item 25) ([#317](https://github.com/Fabiuu/Omni-Day-Trade/issues/317)) ([fba7b98](https://github.com/Fabiuu/Omni-Day-Trade/commit/fba7b9834811afb8b0f5756926ee945be67c92ee))
* **web:** acessibilidade do painel (item 28) ([#469](https://github.com/Fabiuu/Omni-Day-Trade/issues/469)) ([f00081b](https://github.com/Fabiuu/Omni-Day-Trade/commit/f00081b16f6efa845c5af06a520859a8e433cabc))
* **web:** pagina raio-x do painel (item 22) ([#446](https://github.com/Fabiuu/Omni-Day-Trade/issues/446)) ([a157d19](https://github.com/Fabiuu/Omni-Day-Trade/commit/a157d19d2704c8e3324bef21237e1733384aea99))
* **web:** relatorio offline CSV (item 27) ([#470](https://github.com/Fabiuu/Omni-Day-Trade/issues/470)) ([0691861](https://github.com/Fabiuu/Omni-Day-Trade/commit/06918615d8060f94c6e3ee96732081aebed2fed8))


### Bug Fixes

* /api/forex/status devolve 200 {pc:offline} em vez de 503 com PC fora (Fixes [#323](https://github.com/Fabiuu/Omni-Day-Trade/issues/323)) ([#325](https://github.com/Fabiuu/Omni-Day-Trade/issues/325)) ([0341ca9](https://github.com/Fabiuu/Omni-Day-Trade/commit/0341ca98a37d3dbbcea8677bcf19502c904bc89c))
* **#274:** cruzamento divergencia x producao no controlador + relancamento automatico ([#310](https://github.com/Fabiuu/Omni-Day-Trade/issues/310)) ([d4220a1](https://github.com/Fabiuu/Omni-Day-Trade/commit/d4220a1d0de1934b0f6f05ecf535b4bf873e1819))
* **#300:** relógio fake determinístico sob carga (família [#290](https://github.com/Fabiuu/Omni-Day-Trade/issues/290)) ([6c58eee](https://github.com/Fabiuu/Omni-Day-Trade/commit/6c58eeeb3831ea786bbf7920a290c49396f25924))
* **#70 fatia 2b runner:** recibo perdido na race da borda reconcilia e adota ([#80](https://github.com/Fabiuu/Omni-Day-Trade/issues/80)) ([a968085](https://github.com/Fabiuu/Omni-Day-Trade/commit/a968085cf579baf43855d7e3578ba6cc92527d37))
* 268: fallback forcado com reserva antecipada E-20 e candidato do painel no_quorum ([#271](https://github.com/Fabiuu/Omni-Day-Trade/issues/271)) ([70e81fa](https://github.com/Fabiuu/Omni-Day-Trade/commit/70e81faefa7d99a193875e77af5b2d23725d4b14))
* 269: retry com cooldown (6h) e teto por fonte para latches http da news ([#273](https://github.com/Fabiuu/Omni-Day-Trade/issues/273)) ([1bfd9f0](https://github.com/Fabiuu/Omni-Day-Trade/commit/1bfd9f0316fbfb2924981edab36e5aeca652e4e0))
* aba Erros com fail-safe no teste de persistencia e quebra de texto na tabela ([#445](https://github.com/Fabiuu/Omni-Day-Trade/issues/445)) ([2982f55](https://github.com/Fabiuu/Omni-Day-Trade/commit/2982f5549b80e5a49ff0b035609dcc2fd0735cc1))
* aceita liquidacao fora de ordem no streak ([#541](https://github.com/Fabiuu/Omni-Day-Trade/issues/541)) ([0b40c21](https://github.com/Fabiuu/Omni-Day-Trade/commit/0b40c21c5a2692f0b336672046a5fd0e16fa4b86))
* adiciona correção para dispatch_refused resolved_no_buy ([fc927a0](https://github.com/Fabiuu/Omni-Day-Trade/commit/fc927a04986e7febc057ac8862086bcf6cf75cde)), refs [#64](https://github.com/Fabiuu/Omni-Day-Trade/issues/64)
* adocao admin grava resultado, lucro e placar (Refs [#70](https://github.com/Fabiuu/Omni-Day-Trade/issues/70)) ([#73](https://github.com/Fabiuu/Omni-Day-Trade/issues/73)) ([46455c4](https://github.com/Fabiuu/Omni-Day-Trade/commit/46455c4d713c91259e14ffa35c8fddab0e8e4f45))
* alinha release do repo a versao 1.1.0 do instalador (item 8) ([#586](https://github.com/Fabiuu/Omni-Day-Trade/issues/586)) ([b1d7699](https://github.com/Fabiuu/Omni-Day-Trade/commit/b1d769933df802ca00cec4c27263167d9d4aa565))
* bootstrap cria ~/venv312 (python do codespace bloqueia pip --user; idempotente) ([#52](https://github.com/Fabiuu/Omni-Day-Trade/issues/52)) ([a15f203](https://github.com/Fabiuu/Omni-Day-Trade/commit/a15f203938c019226f2fcfc23527fca9e3efee19))
* bootstrap sys.path na entrada portatil da longa ([#530](https://github.com/Fabiuu/Omni-Day-Trade/issues/530)) ([4d458b9](https://github.com/Fabiuu/Omni-Day-Trade/commit/4d458b9122ca94d1c045f70646acbe4fe8b5e079))
* calibra limiar ATR de vol extrema no percentil 99,9 real (item 21) ([#565](https://github.com/Fabiuu/Omni-Day-Trade/issues/565)) ([d376191](https://github.com/Fabiuu/Omni-Day-Trade/commit/d376191da6c9d4196a531a6f784f89ffbde90459))
* chama ciclo noturno na entrada portatil da longa (issue 342) ([#529](https://github.com/Fabiuu/Omni-Day-Trade/issues/529)) ([fe62177](https://github.com/Fabiuu/Omni-Day-Trade/commit/fe6217722369fb90100ce30c67c6c45a3d5dc1dc))
* **ci:** auto-merge so para Dependabot ([#86](https://github.com/Fabiuu/Omni-Day-Trade/issues/86)) ([323de0a](https://github.com/Fabiuu/Omni-Day-Trade/commit/323de0a979c98a304356cdd3070ad8f1c2c94b44))
* **ci:** dry-windows valida /saude 503 COM o motivo esperado (ordem 00:31) ([#36](https://github.com/Fabiuu/Omni-Day-Trade/issues/36)) ([53135ea](https://github.com/Fabiuu/Omni-Day-Trade/commit/53135eaa9464eaccddd3a11759b0246d5813017c)), refs [#6](https://github.com/Fabiuu/Omni-Day-Trade/issues/6)
* classifica o 429 final como rate_limited ([#443](https://github.com/Fabiuu/Omni-Day-Trade/issues/443)) ([b67e637](https://github.com/Fabiuu/Omni-Day-Trade/commit/b67e6374c7abb15d67a5082189e97ddf078df7d9))
* correcoes 30/11 + incidente 01/12 (B2/B3/B4/B5) — Closes [#64](https://github.com/Fabiuu/Omni-Day-Trade/issues/64) ([#67](https://github.com/Fabiuu/Omni-Day-Trade/issues/67)) ([c405088](https://github.com/Fabiuu/Omni-Day-Trade/commit/c405088b0ab5238de429cda64ed1e844a1bf0f1b))
* corrida da intent orfa — margem de envio no fim do episodio + re-check pre-buy (opcao A) ([#309](https://github.com/Fabiuu/Omni-Day-Trade/issues/309)) ([b190b16](https://github.com/Fabiuu/Omni-Day-Trade/commit/b190b16a2c16ffa9a00e61715730f3ce9afd39c0))
* deduplica aviso de payout por contrato ([#390](https://github.com/Fabiuu/Omni-Day-Trade/issues/390)) ([978cdc8](https://github.com/Fabiuu/Omni-Day-Trade/commit/978cdc87aafead838257297aa7fa7dfad94bcf97))
* delta do item 17 medido antes do piso final de peso ([#572](https://github.com/Fabiuu/Omni-Day-Trade/issues/572)) ([ae999f3](https://github.com/Fabiuu/Omni-Day-Trade/commit/ae999f31d0c49bef3180c4bae3f1fb2b0760634d))
* **demo:** mostrar a regra e o valor que dispararam o HALT ([#344](https://github.com/Fabiuu/Omni-Day-Trade/issues/344)) ([99566ab](https://github.com/Fabiuu/Omni-Day-Trade/commit/99566ab43d1be252382e11197bd3821a2658d5c0))
* deriva base URL das rotas de auth da origem da requisição (preview login) ([#182](https://github.com/Fabiuu/Omni-Day-Trade/issues/182)) ([f1d2d55](https://github.com/Fabiuu/Omni-Day-Trade/commit/f1d2d555c2bea5d086c9661dc8b1d38d5cb4b549))
* descarta arquivo removido do manifesto de shards e inclui *_test.py no glob ([#185](https://github.com/Fabiuu/Omni-Day-Trade/issues/185)) ([8cae9a0](https://github.com/Fabiuu/Omni-Day-Trade/commit/8cae9a016335ce127f6676ba7345a9235d0f32b6))
* diagnostica toggles demo invalidos sem registrar valores ([#407](https://github.com/Fabiuu/Omni-Day-Trade/issues/407)) ([4152bdb](https://github.com/Fabiuu/Omni-Day-Trade/commit/4152bdb2a10f64a3330a1b02bf05f1fecaef6584))
* dispatch tardio de frescor vira retry sem HALT (issue 251) ([#555](https://github.com/Fabiuu/Omni-Day-Trade/issues/555)) ([b5dc383](https://github.com/Fabiuu/Omni-Day-Trade/commit/b5dc383bc096f200a88b55bcbdd04cfafa467b5a))
* empilhar mesmo par mesma direcao na mesma borda nas reservas ([#570](https://github.com/Fabiuu/Omni-Day-Trade/issues/570)) ([8c7ae78](https://github.com/Fabiuu/Omni-Day-Trade/commit/8c7ae783a0d461f1d050bd6e8b5a7607161a1332))
* evidencia DRY via IO.File.WriteAllText (win2025 rejeita Set-Content -Encoding; mesmo padrao do dry-windows 7a8bfc2) ([#40](https://github.com/Fabiuu/Omni-Day-Trade/issues/40)) ([34f31a9](https://github.com/Fabiuu/Omni-Day-Trade/commit/34f31a9c6baceebe71fd4ba3605e32029e31e365))
* fallback HEAD^ no ignore-build da Vercel (limite 100 deploys/dia) ([#208](https://github.com/Fabiuu/Omni-Day-Trade/issues/208)) ([ea23f11](https://github.com/Fabiuu/Omni-Day-Trade/commit/ea23f1165a9f04dbccab9df9deb89c36b7603db5))
* fecha corrida no WebSocket (close sujo, fila de ticks e rate limit) ([#513](https://github.com/Fabiuu/Omni-Day-Trade/issues/513)) ([8c08134](https://github.com/Fabiuu/Omni-Day-Trade/commit/8c081349c38270cc1047141453b9cf8afd985a72))
* fecha intent das recusas pos-binding do REAL como resolved_no_buy ([#545](https://github.com/Fabiuu/Omni-Day-Trade/issues/545)) ([cf50e01](https://github.com/Fabiuu/Omni-Day-Trade/commit/cf50e01789d99c9cf3fbceac242c8f342fe4b9ef))
* fecha ordem orfa no restart sem duplicar contrato ([#510](https://github.com/Fabiuu/Omni-Day-Trade/issues/510)) ([823c7e5](https://github.com/Fabiuu/Omni-Day-Trade/commit/823c7e5fe17a47f49f971b19de75ac6943c75160))
* gaps de campo dos itens 6, 14, 17 e empilhar no registro ([#568](https://github.com/Fabiuu/Omni-Day-Trade/issues/568)) ([7c57b25](https://github.com/Fabiuu/Omni-Day-Trade/commit/7c57b254aa856e8126e0ecba9f7b73a758414315))
* grava votos dos 11 papeis na decisao de compra ([#519](https://github.com/Fabiuu/Omni-Day-Trade/issues/519)) ([f5eebcc](https://github.com/Fabiuu/Omni-Day-Trade/commit/f5eebcc78a7605eccdd123491eb89962aa7cc205))
* heartbeat no futuro nao mostra robo vivo no painel ([#511](https://github.com/Fabiuu/Omni-Day-Trade/issues/511)) ([779f579](https://github.com/Fabiuu/Omni-Day-Trade/commit/779f579f69bdef3853ba3b86398e6e61558f3b58))
* **i284:** flake de tempo real, sell_time alem do STOP + atraso injetado deterministico ([#316](https://github.com/Fabiuu/Omni-Day-Trade/issues/316)) ([ddf7069](https://github.com/Fabiuu/Omni-Day-Trade/commit/ddf7069493adcccfc8c23e12fa32c19693a75b36)), refs [#314](https://github.com/Fabiuu/Omni-Day-Trade/issues/314)
* inclui mensagem sanitizada no marcador sem_sinal do backtest ([#256](https://github.com/Fabiuu/Omni-Day-Trade/issues/256)) ([caf0916](https://github.com/Fabiuu/Omni-Day-Trade/commit/caf0916bcf6bfdac9415104f998e6c0fb086dc2d))
* liga itens 15 e 16 no perfil do instalador ([#497](https://github.com/Fabiuu/Omni-Day-Trade/issues/497)) ([61ee6b7](https://github.com/Fabiuu/Omni-Day-Trade/commit/61ee6b73d07bb7557e34cc4015cffb7c8d32e5b3))
* mede tolerancia de candle da reserva pela decisao pronta ([#531](https://github.com/Fabiuu/Omni-Day-Trade/issues/531)) ([9be9534](https://github.com/Fabiuu/Omni-Day-Trade/commit/9be953412c7e0faf035736f32c00ba3c44b065f9))
* medicao do item 2 le order_intents settled e ledger 34/35 ([#499](https://github.com/Fabiuu/Omni-Day-Trade/issues/499)) ([5a3d5f0](https://github.com/Fabiuu/Omni-Day-Trade/commit/5a3d5f05da4e0f49b3e497edbdf68d4abcf81b66))
* migracao sem escrever antes da checagem e sem commitar tx alheia ([#515](https://github.com/Fabiuu/Omni-Day-Trade/issues/515)) ([821d3dd](https://github.com/Fabiuu/Omni-Day-Trade/commit/821d3dde30c39ce2204b915a2ea0d5132c20bc6f))
* mostra motivo detalhado do HALT no painel ([#220](https://github.com/Fabiuu/Omni-Day-Trade/issues/220)) ([26fa884](https://github.com/Fabiuu/Omni-Day-Trade/commit/26fa88422baf4218170da2b6f29dc56804e34888))
* observabilidade EV 15min e regime do item 14 na borda ([#567](https://github.com/Fabiuu/Omni-Day-Trade/issues/567)) ([0c0e016](https://github.com/Fabiuu/Omni-Day-Trade/commit/0c0e016f165276bbe1934b456540cefe1e25e1ea))
* onda de votacao de 4 pares cabe na janela da borda ([#535](https://github.com/Fabiuu/Omni-Day-Trade/issues/535)) ([f3ca05c](https://github.com/Fabiuu/Omni-Day-Trade/commit/f3ca05c2844f94c85314f7fbcbe9850ff8be01b6))
* onda de votacao do tamanho da concorrencia ([#534](https://github.com/Fabiuu/Omni-Day-Trade/issues/534)) ([04deacf](https://github.com/Fabiuu/Omni-Day-Trade/commit/04deacffa95a6e36e16df03900466b050b43510f))
* **ops:** identificadores partidos em supervisor_producao.ps1 (erro de parse) ([#118](https://github.com/Fabiuu/Omni-Day-Trade/issues/118)) ([c347cd8](https://github.com/Fabiuu/Omni-Day-Trade/commit/c347cd8542a7ec6300e8048d13191e4007d963dd))
* origem por limite de perda em vez de chave unica (issue 228) ([#554](https://github.com/Fabiuu/Omni-Day-Trade/issues/554)) ([5ba7776](https://github.com/Fabiuu/Omni-Day-Trade/commit/5ba7776ca830d7bc29d1796594c28dc5972535e6))
* pausa antes de cada subepisodio ([#492](https://github.com/Fabiuu/Omni-Day-Trade/issues/492)) ([6189e1b](https://github.com/Fabiuu/Omni-Day-Trade/commit/6189e1b3b9c195197531e8522c66c4d5651ad831))
* payout efetivo nunca 0.0 - provider da proposta DEMO (TOTAL), piso 1.75 logado e rejeicao paper contada ([#128](https://github.com/Fabiuu/Omni-Day-Trade/issues/128)) ([#134](https://github.com/Fabiuu/Omni-Day-Trade/issues/134)) ([3b41c5d](https://github.com/Fabiuu/Omni-Day-Trade/commit/3b41c5d981c615297fd3707af68d11d7197cc3ca))
* permite redução parcial da exposição por moeda ([#333](https://github.com/Fabiuu/Omni-Day-Trade/issues/333)) ([84a1e61](https://github.com/Fabiuu/Omni-Day-Trade/commit/84a1e618b4613b23613de9932b37f51fc4724360))
* pill em HALT e idioma da primeira abertura ligado ([#549](https://github.com/Fabiuu/Omni-Day-Trade/issues/549)) ([1f73b87](https://github.com/Fabiuu/Omni-Day-Trade/commit/1f73b87599a95f27fa2b9318ae5a3e7f12f0a2b1))
* preserva a cadencia DEMO quando nao ha votos ([#405](https://github.com/Fabiuu/Omni-Day-Trade/issues/405)) ([17ac9e2](https://github.com/Fabiuu/Omni-Day-Trade/commit/17ac9e218292fcaacdcb4ac4670df9a24d551300))
* preserva vaga para entrada com sombra lateral ([#329](https://github.com/Fabiuu/Omni-Day-Trade/issues/329)) ([755b106](https://github.com/Fabiuu/Omni-Day-Trade/commit/755b106dc81d280f63807dfb623d252aa4ad5036))
* reconecta sessao morta antes da espera do tail ([#539](https://github.com/Fabiuu/Omni-Day-Trade/issues/539)) ([0bb7918](https://github.com/Fabiuu/Omni-Day-Trade/commit/0bb79189347938949df87cf99d152ce23e4c9cf9))
* reconecta sessao morta antes da reserva e retenta uma vez ([#537](https://github.com/Fabiuu/Omni-Day-Trade/issues/537)) ([9f76d1a](https://github.com/Fabiuu/Omni-Day-Trade/commit/9f76d1a66f814fb220743cace8b970f8bd6b9413))
* regime da memoria no item 17 e tokei_events no dispatch do item 5 ([#569](https://github.com/Fabiuu/Omni-Day-Trade/issues/569)) ([d3549e7](https://github.com/Fabiuu/Omni-Day-Trade/commit/d3549e78493949c52e6bdef1263f81fb15355e0a))
* registra entrypoints vivos do painel/bootstrap/backup na trava de modulos ([#576](https://github.com/Fabiuu/Omni-Day-Trade/issues/576)) ([73872f5](https://github.com/Fabiuu/Omni-Day-Trade/commit/73872f5484583c83875c857a656f378c94bbfbd2))
* registra lacunas de candles recusadas ([#381](https://github.com/Fabiuu/Omni-Day-Trade/issues/381)) ([a9d6548](https://github.com/Fabiuu/Omni-Day-Trade/commit/a9d6548f6a4b7fc80847cb7c747a944551f7e9f2))
* regua unica de payout 1.75 no backtest (ordem registrada 03/12) ([#144](https://github.com/Fabiuu/Omni-Day-Trade/issues/144)) ([c52c564](https://github.com/Fabiuu/Omni-Day-Trade/commit/c52c5646504029acd1f7b0b0a305b6d3fec60510))
* **relay:** segredo HMAC so de espacos falha fechado (503, nao assina) ([c77a37f](https://github.com/Fabiuu/Omni-Day-Trade/commit/c77a37f7d7a506f3a21a99e9c2f8ce761159a117))
* remove caminho sintetico da producao ([#561](https://github.com/Fabiuu/Omni-Day-Trade/issues/561)) ([7a45af9](https://github.com/Fabiuu/Omni-Day-Trade/commit/7a45af97fcc1aec2c6969fac0957ae0b2044a0fb))
* resolve borda nos skips pre-pipeline e bate progresso real ([#528](https://github.com/Fabiuu/Omni-Day-Trade/issues/528)) ([7971448](https://github.com/Fabiuu/Omni-Day-Trade/commit/7971448610d7f68c353e0be193350e9889cf9481))
* restaura a entrada DEMO sem votos válidos ([#394](https://github.com/Fabiuu/Omni-Day-Trade/issues/394)) ([2900934](https://github.com/Fabiuu/Omni-Day-Trade/commit/2900934e3f8c3c4aad5de35ef922f164a5807296))
* retencao de ticks atomica e com validacao estrita de dias ([#516](https://github.com/Fabiuu/Omni-Day-Trade/issues/516)) ([3222d28](https://github.com/Fabiuu/Omni-Day-Trade/commit/3222d2843f3f7b696b4434b04b86df05249a10ea))
* retry com backoff no handshake 429 da coleta publica (item 4) ([3e45123](https://github.com/Fabiuu/Omni-Day-Trade/commit/3e451231a323ae51e7c38ddaea67a88cb9ce9b0c))
* retry com backoff no handshake 429 da coleta publica (item 4) ([74623c6](https://github.com/Fabiuu/Omni-Day-Trade/commit/74623c6b7f9d3fe9d6f2e29ea86ca097ed8f8e54))
* robustez status cache migracao stooq retencao ([#552](https://github.com/Fabiuu/Omni-Day-Trade/issues/552)) ([bd1da5e](https://github.com/Fabiuu/Omni-Day-Trade/commit/bd1da5e6453678930741b2c30cc3a2436719f998))
* **runner:** universo25 para de quebrar o feed pos-[#71](https://github.com/Fabiuu/Omni-Day-Trade/issues/71) + testes alinhados ([#125](https://github.com/Fabiuu/Omni-Day-Trade/issues/125)) ([a62d832](https://github.com/Fabiuu/Omni-Day-Trade/commit/a62d8321ded56aebb05f82a80b81521855eac3a8))
* sonda do item 13 v1.1.0 — fixa cache do numba e gancho de diagnóstico ([#396](https://github.com/Fabiuu/Omni-Day-Trade/issues/396)) ([cc40466](https://github.com/Fabiuu/Omni-Day-Trade/commit/cc404664401cb5f4cf1047cb2c7bd2cd322a74a1))
* STOP rechecado antes do buy e liquidacao contraditoria recusada ([#514](https://github.com/Fabiuu/Omni-Day-Trade/issues/514)) ([4c8a1f2](https://github.com/Fabiuu/Omni-Day-Trade/commit/4c8a1f256ab5548dd3f6101dc5cb45e0ae41e4e6))
* **tests:** injeta state_writer no loop_continuo - mata flake do relogio real (Closes [#55](https://github.com/Fabiuu/Omni-Day-Trade/issues/55)) ([#56](https://github.com/Fabiuu/Omni-Day-Trade/issues/56)) ([adf5f0c](https://github.com/Fabiuu/Omni-Day-Trade/commit/adf5f0c065961097fd1bca5f91749afa1d81dc1b))
* timer do ciclo noturno durante episodio e pausa (issue 342) ([#558](https://github.com/Fabiuu/Omni-Day-Trade/issues/558)) ([0a1effd](https://github.com/Fabiuu/Omni-Day-Trade/commit/0a1effde95f49055a77a57e034a9d37a019618f0))
* tokei no guard final vira retry sem manual review ([#563](https://github.com/Fabiuu/Omni-Day-Trade/issues/563)) ([2570d3c](https://github.com/Fabiuu/Omni-Day-Trade/commit/2570d3cfd8f187970e2a6466e5bf2e68ddbc62c6))
* valida a versao do websockets no startup ([#403](https://github.com/Fabiuu/Omni-Day-Trade/issues/403)) ([f6990b7](https://github.com/Fabiuu/Omni-Day-Trade/commit/f6990b734a7f78ee6d94dbd3d7c6f0b7eeb0c1a2))
* votes log com marcador UTC (votes-utc-YYYY-MM-DD.jsonl) ([#69](https://github.com/Fabiuu/Omni-Day-Trade/issues/69)) ([795bc3b](https://github.com/Fabiuu/Omni-Day-Trade/commit/795bc3b8801404ced0a0dbe17948e117c44bebae))
* **web:** painel full-bleed responsivo em retrato e paisagem ([#460](https://github.com/Fabiuu/Omni-Day-Trade/issues/460)) ([a9e34a5](https://github.com/Fabiuu/Omni-Day-Trade/commit/a9e34a5f3ec8b0952d64015acd5c9b6f67a6f7ef))
