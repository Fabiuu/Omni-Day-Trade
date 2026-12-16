"""Flags do 1o update (3B) — leitura estrita com default do BUILD.

Decisao (o dono via assistente, relay parent): TUDO LIGADO POR PADRAO no
build do update; '0' = rollback. Enquanto dry/soak nao provam, os ensaios
controlam a variavel explicitamente. Valor ausente = DEFAULT DO BUILD
(ligado); so '0' desliga; qualquer outro valor = fail-closed DESLIGADO
(flag mal configurada nunca liga caminho novo).
"""

# Defaults do build do 1o update (15:23): ligado por padrao.
DEFAULTS_BUILD = {
    'ODT_MULTI_PAR': True,     # item 1: multi-par sem teto numerico (1/par)
    'ODT_STAKE_CADEIA': True,  # itens 2/9/10/15: cadeia do stake final
    'ODT_PAR_HORA_SOMBRA': True,  # item 3: bloqueio par×hora em sombra
}


def ligada(nome, env=None):
    """True se a flag esta ligada. Ausente = default do build;
    '1' liga, '0' desliga, outro valor = False (fail-closed).
    Flag desconhecida = False (nunca liga o que nao existe)."""
    import os
    if nome not in DEFAULTS_BUILD:
        return False
    e = os.environ if env is None else env
    v = e.get(nome)
    if v is None:
        return DEFAULTS_BUILD[nome]
    if v == '1':
        return True
    if v == '0':
        return False
    return False
