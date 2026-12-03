"""Item 18 (ordem registrada 03/12): medicao pura da forca do dolar.

Registro aditivo por ciclo: retorno do USD (provider ja existente,
usd_context do anel de papeis) + fechamento diario do DOLAR AMPLO DO
FED (serie FRED DTWEXBGS via cache stooq_fng - NAO e o DXY, cesta
diferente; rotulo 'dolar_amplo_fed', decisao registrada 03/12), cada
um com fonte e idade_s visiveis. READ-ONLY (ordem registrada 03/12):
medicao pura NUNCA dispara fetch nem grava cache - so LE o cache que o
refresh em background ja deixou em disco (padrao somente_cache do
stooq_fng); cache ausente = parte omitida, o ciclo segue. SO journal/audit/exibicao: NUNCA entra no contexto dos
agentes, NUNCA influencia voto, gate, decisao, ordem ou dinheiro
(entrar no contexto dos agentes = item futuro separado, default OFF).

Medicao pura LIGADA por padrao com flag para desligar (mesma regra do
item 11): valor invalido NAO recusa episodio - cai no default ligado
com erro logado claro (excecao documentada em FLAGS_OPT_IN_NOTAS).
Sem dado suficiente = None (padrao None-esconde); falha de leitura =
None, o ciclo segue.
"""
import os

from engine.data import stooq_fng

FLAG_DOLAR_AMPLO_MEDICAO = 'ODT_DOLAR_AMPLO_MEDICAO'
# Validade do dado DTWEXBGS na medicao (ordem registrada 03/12): 7 dias
# cobrem fim de semana, feriado simples e feriadao; a idade_s fica
# visivel na saida, entao quem le sabe que o dado e velho. A borda
# mantem seus 3 dias (_STALE_DIAS_SERIE['DXY']) - o override vale SO
# para esta medicao read-only.
DOLAR_AMPLO_FED_STALE_DIAS = 7
_VALORES_ON = ('1', 'true', 'yes', 'on')
_VALORES_OFF = ('0', 'false', 'no', 'off')


def le_flag_dolar_amplo_medicao(env=None):
    """Le a flag da medicao. Ligada por padrao (medicao pura).

    '1'/'true'/'yes'/'on' liga; '0'/'false'/'no'/'off' desliga
    (case-insensitive). Valor invalido: recusa o valor e cai no default
    ligado, devolvendo (True, erro) para o chamador logar - uma flag de
    medicao NUNCA derruba o ciclo (mesma regra do item 11).
    """
    environ = os.environ if env is None else env
    bruto = environ.get(FLAG_DOLAR_AMPLO_MEDICAO)
    if bruto is None:
        return True, None
    valor = str(bruto).strip().lower()
    if valor in _VALORES_ON:
        return True, None
    if valor in _VALORES_OFF:
        return False, None
    return True, 'flag_invalida_%s=%r' % (FLAG_DOLAR_AMPLO_MEDICAO, bruto)


def _numero(valor):
    return (type(valor) in (int, float) and not isinstance(valor, bool)
            and valor == valor and abs(valor) != float('inf'))


def _parte_usd(usd_context, agora):
    """Parte USD do provider existente: retorno + fonte + idade_s."""
    if not isinstance(usd_context, dict):
        return None
    retorno = usd_context.get('return')
    as_of = usd_context.get('as_of_epoch')
    if not _numero(retorno) or not _numero(as_of):
        return None
    label = usd_context.get('label')
    return dict(
        retorno=float(retorno),
        fonte=str(label) if label else None,
        idade_s=max(0, int(agora - float(as_of))))


def _fetch_nulo(_url, **_kw):
    """fetch_fn que NUNCA toca a rede - modo somente_cache: a medicao
    so le o cache em disco do stooq_fng (padrao _fetch_nulo da borda)."""
    return None


_fetch_nulo.somente_cache = True


def _parte_dolar_amplo(work_root, agora):
    """Parte dolar amplo do Fed: fechamento diario FRED DTWEXBGS
    (cache stooq_fng; NAO e o DXY). READ-ONLY: sem cache em disco =
    None (parte omitida) - a medicao nunca busca nem grava.

    A serie_diaria ja impoe frescor (dado velho demais = None) e
    fail-closed; aqui so a idade_s fica visivel (decisao: so FRED
    diario por ora; intraday = item futuro).
    """
    import datetime as _dt
    # Chave interna do cache stooq_fng ('DXY') e o nome
    # historico do modulo; o ROTULO publico e 'dolar_amplo_fed'.
    rows = stooq_fng.serie_diaria(work_root, 'DXY', agora=agora,
                                  fetch_fn=_fetch_nulo,
                                  stale_dias=DOLAR_AMPLO_FED_STALE_DIAS)
    if not rows:
        return None
    data, valor = rows[-1]
    if not _numero(valor):
        return None
    try:
        ts = _dt.datetime.strptime(data, '%Y-%m-%d').replace(
            tzinfo=_dt.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None
    return dict(
        valor=float(valor), data=str(data),
        fonte='FRED DTWEXBGS (diario)',
        idade_s=max(0, int(agora - ts)))


def mede_dolar_contexto(work_root, usd_context, *, agora=None):
    """Registro da medicao para o journal/exibicao, ou None.

    {'usd': {...}, 'dolar_amplo_fed': {...}} - parte sem dado e
    omitida; as duas ausentes = None (None-esconde). READ-ONLY: sem
    rede e sem escrita em work/ (ordem registrada 03/12). NUNCA levanta.
    """
    try:
        import time as _time
        agora_t = _time.time() if agora is None else float(agora)
        registro = {}
        usd = _parte_usd(usd_context, agora_t)
        if usd is not None:
            registro['usd'] = usd
        amplo = _parte_dolar_amplo(work_root, agora_t)
        if amplo is not None:
            registro['dolar_amplo_fed'] = amplo
        return registro or None
    except Exception:
        return None
