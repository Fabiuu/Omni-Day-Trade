# Item 15: aceite offline da proteção de stake

Modo: DEMO, sem conta real

Implementação já presente na main pela PR #149. Os testes de integração com o runner foram adicionados na PR #233. Este registro documenta o recorte executado, sem mudar o motor, a flag, os testes ou a stake.

## Resultado

No commit `4ef949fb89954a4d92e42a5131787193e8759787`, a execução isolada dos dois arquivos abaixo terminou com **EXIT 0, 17 testes, B=0 e zero skips**. A rede externa ficou bloqueada e a evidência foi gravada fora da árvore. O Codex conferiu o JUnit já produzido, sem repetir o pytest. SHA-256 do JUnit: `1caeef958f73364223cb4a0a5392d2b3e295f379ef838dd383353d0d73547d3f`.

- `tests/test_update1_item15_streak_stake.py`: flag desligada por padrão; redução na proposta após três perdas seguidas, piso de 0,35, sem aumento; vitória quebra a sequência; a janela só expira depois de 1h e cinco bordas.
- `tests/test_update1_item15_runner_e2e.py`: proposta de 1 para 0,50 registrada no journal; a divergência bloqueia a ordem simulada; a terceira recusa dispara `HALT_SISTEMA`; vitória ou expiração das duas janelas mantém o valor fixo de base; o runner não envia ordem com stake reduzida.

O recorte não substitui validação integrada ou suíte completa. Não houve conexão com corretora, ordem real ou teste no PC.
