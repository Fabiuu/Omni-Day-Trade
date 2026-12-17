# Spec item 34 — front do instalador final

- Painel instalado identico ao front novo de producao (referencia
  visual versionada). Aceite final pelo roteiro Windows limpo dos
  itens 13 e 34 (docs/ROTEIRO_WINDOWS_LIMPO_ITEM13_34.md).
- Perfil de fabrica: tudo ligado, exceto remover entradas forcadas
  e trava de volatilidade extrema, que nascem desligados com toggle.
- DEMO|REAL em um clique, sem confirmacao; abre no ultimo modo.
- Upgrade preserva configuracao e dados, migracao sem perda
  provada em copia; desinstalacao limpa.
- Nenhuma credencial ou dado pessoal no pacote.

## Requisitos minimos

- Windows 10/11 64 bits, 8 GB de RAM, 2 GB livres em disco.
- Internet para o feed; sem conta paga, free tier.

## Passo a passo

1. Baixar o instalador e conferir o hash publicado.
2. Executar, escolher a pasta, concluir.
3. Abrir o painel; ele nasce em DEMO por padrao.

## Verificacao pos-install

- Painel abre, modo DEMO visivel, versao no rodape confere.
- Feed atualizando e mercado exibido corretamente.
- REAL so aparece apos o clique do dono, nunca sozinho.
