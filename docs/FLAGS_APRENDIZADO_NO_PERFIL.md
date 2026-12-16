# Flags de aprendizado ligadas no perfil do launcher (commit 1cf8c26a)

Fonte: `_PERFIL_ENV_FIXA` em `scripts/launcher_demo_continuo.py` e os pontos
de uso em `scripts/aceite_1_live_demo.py`, `engine/application/forex_demo_relay.py`.
Todas valem `'1'` no perfil. Sem a env o codigo e byte-identico ao legado.
"Do codigo" = leitura; nenhum efeito foi medido ao vivo.

| Flag | O que altera (do codigo) | Gate/quorum? |
|---|---|---|
| ODT_APRENDIZADO_LLM | (a) memoria de aprendizado no prompt das 6 LLMs (aceite ~5170); (b) pesos aprendidos por agente no select, Beta encolhido, piso 0.5, teto 2.0 (aceite ~7462), em vez de pesos 1; (c) ordem dos pares alternativos pelo ranking (aceite ~4362); (d) pesos no painel (relay ~536) | Pesos mudam o score e o limiar de margem (10% da soma dos pesos); nao mudam presenca no quorum |
| ODT_APRENDIZADO_NUMERICO | (a) Kairo aprende peso por indicador e modula so a CONFIANCA em [0.3, 0.9] (aceite ~2124); (b) peso do Kairo no select x clamp(0.5..1.0), so redutor (aceite ~1998); (c) o Monte Carlo do timemachine usa returns M1 de ~2 semanas em vez da janela curta do feed (aceite ~5078); (d) fator de vol no ranking de pares; (e) painel "o que aprendeu" | Nao muda direcao nem presenca no quorum; muda confianca, peso e o insumo do timemachine |
| ODT_PRE_TREINO | playbook M15 / pre-treino no contexto dos agentes (aceite ~10960) | Nao |
| ODT_GRAFICO | estudo de grafico (velas OHLC, sinais, H1, resumo do estudo de base) no contexto das LLMs de direcao (aceite ~5025, ~5060, ~6055) | Nao |
| ODT_STOOQ_FNG | contexto risk-on/off global (indices Stooq + Fear & Greed) nas 5 LLMs, informativo | Nao |
| ODT_CICLO_NOTURNO | ciclo noturno completo (issue 342): launcher agenda reflexao+treino+prova walk-forward+troca so se melhor entre episodios; runner compoe os pesos da versao ativa do cerebro sobre a base e aplica piso 0,90 no peso final de todas as rotas | Pesos mudam o score; nao mudam presenca no quorum; nada travado por taxa de acerto |

Notas para o soak (HIPOTESES, nao medidas):
- O contrafactual do quorum e do gate usa pesos todos 1; com ODT_APRENDIZADO_LLM
  ligado os pesos reais ficam entre 0.5 e 2.0, entao os numeros offline podem
  diferir do vivo.
- ODT_APRENDIZADO_NUMERICO muda o insumo do timemachine (returns de 2
  semanas); a taxa de abstencao do timemachine medida antes pode nao valer
  com a flag ligada.

Guarda: `tests/test_perfil_flags_aprendizado.py` falha se o conjunto de flags de
aprendizado do perfil mudar sem atualizar este documento.
