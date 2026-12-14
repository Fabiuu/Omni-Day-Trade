# Preparo do instalador e do pacote (Drive) — checklist

Sem instalar nada no PC de teste: instalador final vai pro
Drive e o dono instala. Só DEMO nos testes, free tier.

## Pacote

- [ ] Build do commit final da main, reproduzível: mesmo
      SHA-256 em Linux e Windows, manifest conferido.
- [ ] Hash do pacote registrado no Quadro junto do commit.
- [ ] Pacote sem credencial, sem dado pessoal, sem hostname.
- [ ] Perfil do instalador: tudo ligado de fábrica, exceto
      "Remover entradas forçadas" e trava de volatilidade
      extrema. Conferir exposição de moeda e stake por
      sequência ligados no perfil.
- [ ] Peso mínimo de agente 0,90 em todas as rotas; nenhum
      agente perde voz por taxa de acerto.
- [ ] Ciclo noturno de evolução ligado de fábrica.

## Instalador

- [ ] REAL liberado e funcional, troca DEMO/REAL em um clique
      do dono, sem confirmação; abre no último modo; modo
      ausente/corrompido abre em DEMO; restart volta no último
      modo com alerta, nunca troca sozinho.
- [ ] Engrenagem: stake manual padrão US$ 1 congelada na
      sessão, limites de perda opcionais com "DESLIGADO".
- [ ] Atualização por cima preserva configuração e dados,
      migração sem perda provada em cópia.
- [ ] Desinstalação limpa, sem deixar processo nem porta.

## Entrega

- [ ] Instalador final na pasta do Drive indicada, com hash.
- [ ] Painel instalado conferido lado a lado com a referência
      de design e com o site de produção antes de entregar.
- [ ] Manual de usuário/instalação na main acompanha a versão.
- [ ] Dono instala pessoalmente; nenhum agente instala por ele.
