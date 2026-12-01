# Horarios de mercado e identidade dos ativos

Verificacao oficial: 07/11/2026. Horarios comerciais nao sao prova de saude do
feed nem permissao para operar. Nenhuma ordem foi feita nesta verificacao.

## Diferenca que importa para o fim de semana

- Indices de volatilidade da Deriv sao sinteticos, gerados por algoritmo e nao
  representam moedas, acoes ou commodities. A documentacao confirma operacao
  24 horas por dia, 7 dias por semana, inclusive feriados. A familia inclui
  Volatility 100 nas variantes de tick normal e 1s, que sao instrumentos
  independentes. O grafico oficial R_100/1m foi observado funcionando no sabado.
- Forex tradicional segue sessoes semanais, normalmente descritas como 24/5.
  Nao aplicar fechamento do forex no fim de semana aos indices sinteticos.
- Acoes, indices de bolsas, commodities e ETFs tem sessoes proprias. Nao
  atribuir horario universal por classe. Calendario depende de ativo, produto,
  plataforma, feriado e horario de verao.
- Nem tudo em "Derived Indices" e continuo: a tabela oficial mostra AUD Basket
  de segunda a sexta. A propria pagina usa "most indices". Nao tornar todos os
  derivados 24/7 por inferencia. Mesmo 24/7 admite manutencao/indisponibilidade.

Fontes oficiais lidas:
- https://traders-academy.deriv.com/trading-guides/guide-to-understanding-volatility-indices
  Identidade sintetica, variantes de ticks independentes e disponibilidade24/7.
- https://trade.deriv.com/markets/derived-indices/synthetic-indices
  Maioria dos indices24/7; sem dependencia causal de noticias externas.
- https://trade.deriv.com/trading-specifications
  E uma tabela de CFDs: NAO copiar esses horarios como contrato de Options.

Antes de coleta continua, obter disponibilidade atual do instrumento/produto
correto por superficie oficial; nao hardcodear a tabela de CFDs para DTrader.
Um erro520 nao significa "mercado fechado".

## Separacao dos dados e limites atuais

`engine/data/market_domain.py` distingue hoje BINARY (sinteticos Deriv autorizados
universal do ativo: forex tambem pode existir em Options. Nao inferir sintetico
apenas pelo nome do produto.

O contexto de sentimento forex tem classe propria e allowlist positiva de pares
reais em `engine/data/forex_sentiment.py`; rejeita sinteticos mesmo se alguem os
incluir na whitelist. Isso nao transforma a tabela candles num schema completo
multi-broker/multi-classe. Nao afirmar que essa migracao ja foi feita.

Para entrada nova, fonte/classe/simbolo/granularidade/epoch UTC precisam acompanhar
cada lote. Manter datasets/proveniencia separados na importacao. Nao misturar
R_100 com 1HZ100V; nao mapear nenhum deles a EURUSD, indices de bolsa ou volume
real de ordens. Candles sinteticos nao sao dados artificialmente criados para
um teste: sao cotacoes reais de um instrumento sintetico. Rotular essa diferenca.

Antes de ampliar o schema do motor para forex, exigir migracao explicita e
regressoes de isolamento. Neste checkpoint nao foi ativado forex, nenhuma fonte
nova nem a coleta continua. Dados reais do CSV ainda aguardados.

## Cuidado com o uso analitico

A pagina comercial oficial alerta que padroes historicos em sinteticos podem
ser coincidencia e que eles nao tem livro de ofertas. A academia descreve usos
tecnicos, mas isso nao prova previsibilidade ou vantagem. Nenhum indicador,
volume-proxy, teste sintetico ou grafico ao vivo comprova calibracao ou lucro.
