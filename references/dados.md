# Dados e modelos prontos — guia verificado

**Verificado em 2026-11-05.** Base: pesquisa dedicada de dados e modelos (relatório interno "Dados e modelos prontos pro robô", 2026-11-05) + verificações ao vivo listadas abaixo.

## Aviso crucial: índices sintéticos da Deriv são RNG

Os sintéticos (R_50, R_100, Boom, Crash etc.) são **gerados por um gerador de números aleatórios auditado da Deriv, não por um mercado real**. Consequência: histórico longo NÃO ensina padrões neles — não há regime nem memória para aprender. Então:

- Análise histórica, estatísticas de regime/hora e "situações parecidas" (tarefa 05) rodam sobre **ativos reais (forex)**.
- Nos sintéticos, o motor usa apenas estatísticas recentes, filtros de execução e o debate; ninguém "aprende o passado" do RNG.

## Fontes de dados

### Deriv — primária para execução e dados em tempo real

- Ticks e candles pela própria API (`ticks`, `ticks_history`): `references/deriv-api.md`. Script pronto: `scripts/download_deriv_candles.py` (rodar do PC do dono).
- O **coletor de ticks (tarefa 01) roda desde o dia 1**: esse histórico próprio vira o principal ativo de teste da fase de binárias.

### Não usar

- **CryptoCompare: plano gratuito encerrado** (verificado na pesquisa, 2026-11-05). Não integrar.

## Modelos de previsão (tarefa futura de previsão)

| Modelo | Pacote/versão fixada | Licença | Observação |
| --- | --- | --- | --- |


## Estatísticas pré-computadas (tarefa 05)

Em vez de jogar histórico cru na IA, o projeto pré-computa offline: tabela regime × hora × ativo com taxas históricas, e um recuperador de "situações parecidas" (vizinhos próximos no vetor de indicadores). Os agentes recebem **10 a 20 números** por candidato — barato e direto.
