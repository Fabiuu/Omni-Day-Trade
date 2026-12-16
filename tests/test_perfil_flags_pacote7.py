import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]
SRC = (RAIZ / 'scripts' / 'launcher_demo_continuo.py').read_text(
    encoding='utf-8')
BLOCO = SRC[SRC.index('_PERFIL_ENV_FIXA = {'):]
BLOCO = BLOCO[:BLOCO.index('\n}\n')]

NOVAS = ('ODT_SAUDE_LINHAS', 'ODT_MACRO_OFICIAL_FETCH', 'ODT_PARSE_ABSTENCAO',
         'ODT_MEDIDOR_RESERVA', 'ODT_SALDO_JSON', 'ODT_SALDO_ULTIMO',
         'ODT_COBERTURA_JANELA')
JA_ON = ('ODT_CICLO_PRESO', 'ODT_CANDLE_TICKS', 'ODT_ERROS_LOG')


def test_flags_do_pacote7_no_perfil_do_dry():
    for f in NOVAS + JA_ON:
        assert "'%s': '1'" % f in BLOCO, f


def test_sem_flag_de_ordem_real_e_com_warming_up():
    for proibida in ('ODT_REAL', 'ODT_E105'):
        assert proibida not in BLOCO
    # Nada desligado no perfil de fabrica: warming-up ligado com a
    # migracao da coluna (relay tolera a ausencia via PGRST204).
    assert "'ODT_WARMING_UP_ESTADO': '1'" in BLOCO


def test_cada_flag_nova_existe_no_codigo_e_default_off():
    import re
    todo = ''.join(p.read_text(encoding='utf-8', errors='ignore')
                   for d in ('engine', 'scripts')
                   for p in (RAIZ / d).rglob('*.py')
                   if p.name != 'launcher_demo_continuo.py')
    for f in NOVAS:
        assert f in todo, f
        assert not re.search(r"environ\.setdefault\('%s', '1'" % f, todo)
