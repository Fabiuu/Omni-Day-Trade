"""Instrumento de captura e delta do bug 16 (saldo/settle) - somente leitura.

Captura: le o painel local (HTTP) e o banco (mode=ro + query_only) e
imprime uma linha JSON com prefixo CAPTURA_BUG16 contendo apenas
agregados e numeros em whitelist. Nunca imprime identificadores de
contrato/conta/ordem, tokens, segredos, texto livre de erro nem
horarios de ordem. Nao escreve em banco, arquivo ou rede: os unicos
GETs sao de status.

Delta uma unica vez (avalia_delta): dadas tres leituras do mesmo
settle (pre, pos60, pos5m), o settle tem de aparecer exatamente uma
vez: contagem de settles sobe +1 de pre para pos60 e nao sobe em
pos5m; o credito no saldo de pos60 sobre o saldo pos-compra e o
payout no win e zero no loss; o saldo de pos5m e igual ao de pos60;
wins/losses sobe +1 no lado certo; nenhum erro bought_unrecorded.
Settle repetido em pos5m e duplicado; contrato que some sem settle
registrado e orfao. Qualquer divergencia reprova (fail-closed):
campo ausente ou nao numerico tambem reprova, nunca aprova por
omissao.

Uso:
    python -m analysis.prova_bug16 --rotulo base
    python -m analysis.prova_bug16 --rotulo pre \
        --base-dir <pasta-da-instalacao> --base-url <url-do-painel>
    python -m analysis.prova_bug16 --pre pre.txt --pos60 pos60.txt \
        --pos5m pos5m.txt

--base-dir e --base-url aceitam as variaveis de ambiente
OMNI_DAY_TRADE_HOME e OMNI_PANEL_URL. Saida da comparacao: uma linha
JSON com prefixo DELTA_BUG16; codigo 0 = PASS, 1 = FAIL.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sqlite3
import sys
import urllib.request

PREFIXO_CAPTURA = "CAPTURA_BUG16 "
PREFIXO_DELTA = "DELTA_BUG16 "
TOLERANCIA = 0.005
_ENUM_SEGURO = re.compile(r"^[a-z][a-z0-9_]{0,29}$")


def _numero(valor):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return valor


def _enum(valor):
    if isinstance(valor, str) and _ENUM_SEGURO.match(valor):
        return valor
    return None


def _get(base_url, caminho):
    try:
        with urllib.request.urlopen(base_url + caminho, timeout=8) as resp:
            return resp.status, json.loads(resp.read())
    except Exception as exc:  # so o tipo: a mensagem pode carregar caminho
        return None, {"erro": type(exc).__name__}


def _ler_texto_curto(caminho):
    try:
        with open(caminho, encoding="utf-8") as arq:
            return arq.read().strip()[:40] or None
    except OSError:
        return None


def coletar(rotulo, base_dir, base_url):
    """Uma leitura agregada e somente-leitura; dict sem identificadores."""
    out = {"rotulo": rotulo}
    out["version"] = _ler_texto_curto(os.path.join(base_dir, "VERSION"))
    out["commit"] = _ler_texto_curto(os.path.join(base_dir, "COMMIT"))
    try:
        with urllib.request.urlopen(base_url + "/health", timeout=5) as resp:
            out["health"] = resp.status
    except Exception as exc:
        out["health"] = type(exc).__name__

    status, rel = _get(base_url, "/api/forex/relay/status")
    if not isinstance(rel, dict):
        rel = {}
    out["relay_http"] = status
    out["relay_estado"] = _enum(rel.get("estado_robo"))
    out["real_ativo"] = rel.get("real_ativo") is True
    out["demo_auth"] = rel.get("conta_demo_autenticada") is True
    out["saldo_demo"] = _numero(rel.get("saldo_demo"))
    stats = rel.get("stats_dia") if isinstance(rel.get("stats_dia"), dict) else {}
    out["stats"] = {k: _numero(stats.get(k)) for k in
                    ("trades_dia", "wins_dia", "losses_dia", "resultado_dia",
                     "wins_total", "losses_total")}
    out["contrato_aberto_presente"] = bool(rel.get("contrato_aberto"))
    ultimo_buy = rel.get("ultimo_buy") if isinstance(rel.get("ultimo_buy"), dict) else {}
    out["ultimo_buy"] = {k: _numero(ultimo_buy.get(k)) for k in
                         ("balance_after", "payout", "stake")}

    status, continuo = _get(base_url, "/api/continuo/status")
    out["continuo_http"] = status
    out["continuo_live"] = (continuo.get("live") is True
                            if isinstance(continuo, dict) else None)

    status, painel = _get(base_url, "/api/painel/status")
    if not isinstance(painel, dict):
        painel = {}
    out["painel_http"] = status
    out["painel"] = {
        "mode": _enum(painel.get("mode")),
        "running": painel.get("running") is True,
        "trades_today": _numero(painel.get("trades_today")),
        "wins_today": _numero(painel.get("wins_today")),
        "daily_loss": _numero(painel.get("daily_loss")),
    }

    _, erros = _get(base_url, "/api/forex/relay/erros")
    lista = []
    if isinstance(erros, dict):
        lista = erros.get("erros") or erros.get("items") or []
    if isinstance(lista, list):
        tipos = collections.Counter(
            _enum(item.get("tipo")) or _enum(item.get("codigo")) or "outro"
            for item in lista if isinstance(item, dict))
        out["erros_total"] = len(lista)
        out["erros_tipos"] = dict(tipos.most_common(15))
        out["erros_bought_unrecorded"] = sum(
            1 for item in lista if isinstance(item, dict)
            and "bought_unrecorded" in json.dumps(item, ensure_ascii=False)[:2000])

    for candidato in (os.path.join(base_dir, "work", "saldo.json"),
                      os.path.join(base_dir, "saldo.json")):
        if not os.path.exists(candidato):
            continue
        try:
            with open(candidato, encoding="utf-8") as arq:
                saldo_json = json.load(arq)
            out["saldo_json"] = {
                "saldo_demo": _numero(saldo_json.get("saldo_demo")),
                "saldo": _numero(saldo_json.get("saldo")),
                "balance": _numero(saldo_json.get("balance")),
                "environment": _enum(saldo_json.get("environment")),
                "fonte": _enum(saldo_json.get("fonte")),
                "currency": _enum(str(saldo_json.get("currency") or "").lower()),
            }
            aplicados = saldo_json.get("settles_aplicados")
            out["saldo_json_settles_aplicados_len"] = (
                len(aplicados) if isinstance(aplicados, list) else None)
        except Exception as exc:
            out["saldo_json_erro"] = type(exc).__name__
        break

    caminho_db = os.path.join(base_dir, "data", "omni.db")
    try:
        uri = "file:" + caminho_db.replace("\\", "/") + "?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=5)
        try:
            con.execute("PRAGMA query_only=ON")
            out["db_intents_por_estado"] = {
                _enum(estado) or "outro": total for estado, total in con.execute(
                    "SELECT state, COUNT(*) FROM order_intents GROUP BY state")}
            linha = con.execute(
                "SELECT COUNT(*), SUM(settle_profit > 0),"
                " SUM(settle_profit < 0), ROUND(SUM(settle_profit), 2)"
                " FROM order_intents WHERE state = 'settled'").fetchone()
            out["db_settled"] = {"n": linha[0], "wins": linha[1],
                                 "losses": linha[2], "soma_profit": linha[3]}
            linha = con.execute(
                "SELECT settle_profit FROM order_intents"
                " WHERE state = 'settled'"
                " ORDER BY settle_epoch DESC LIMIT 1").fetchone()
            out["db_ultimo_settle"] = (
                {"profit": _numero(linha[0])} if linha else None)
            for tabela in ("forex_demo_terminal_outbox", "settle_heal_attempts",
                           "boot_reconcile_evidence", "orders"):
                try:
                    out["db_count_" + tabela] = con.execute(
                        'SELECT COUNT(*) FROM "%s"' % tabela).fetchone()[0]
                except sqlite3.Error:
                    out["db_count_" + tabela] = None
            try:
                out["db_outbox_digests_distintos"] = con.execute(
                    "SELECT COUNT(DISTINCT digest)"
                    " FROM forex_demo_terminal_outbox").fetchone()[0]
            except sqlite3.Error:
                out["db_outbox_digests_distintos"] = None
        finally:
            con.close()
    except Exception as exc:
        out["db_erro"] = type(exc).__name__
    return out


def extrai_captura(texto):
    """Extrai o dict de uma linha CAPTURA_BUG16 ou de um JSON puro."""
    for linha in (texto or "").splitlines():
        linha = linha.strip()
        if linha.startswith(PREFIXO_CAPTURA):
            return json.loads(linha[len(PREFIXO_CAPTURA):])
        if linha.startswith("{"):
            return json.loads(linha)
    raise ValueError("captura nao encontrada")


def _settles(leitura):
    settled = leitura.get("db_settled") if isinstance(leitura, dict) else None
    if isinstance(settled, dict):
        return _numero(settled.get("n"))
    return None


def _saldo(leitura):
    return _numero(leitura.get("saldo_demo")) if isinstance(leitura, dict) else None


def _stats(leitura, chave):
    stats = leitura.get("stats") if isinstance(leitura, dict) else None
    if isinstance(stats, dict):
        return _numero(stats.get(chave))
    return None


def avalia_delta(pre, pos60, pos5m):
    """Veredito do delta uma unica vez entre as tres leituras.

    Retorna dict com veredito PASS/FAIL, lado (win/loss/None), os
    deltas medidos e motivos (codigos estaveis, sem texto livre).
    """
    motivos = []
    n_pre, n_pos, n_pos5 = _settles(pre), _settles(pos60), _settles(pos5m)
    saldo_pos, saldo_pos5 = _saldo(pos60), _saldo(pos5m)
    ultimo_buy = pre.get("ultimo_buy") if isinstance(pre, dict) else None
    if not isinstance(ultimo_buy, dict):
        ultimo_buy = {}
    balance_after = _numero(ultimo_buy.get("balance_after"))
    payout = _numero(ultimo_buy.get("payout"))
    stake = _numero(ultimo_buy.get("stake"))
    ultimo_settle = pos60.get("db_ultimo_settle") if isinstance(pos60, dict) else None
    profit = (_numero(ultimo_settle.get("profit"))
              if isinstance(ultimo_settle, dict) else None)

    obrigatorios = (n_pre, n_pos, n_pos5, saldo_pos, saldo_pos5,
                    balance_after, payout, stake, profit)
    if any(valor is None for valor in obrigatorios):
        motivos.append("campo_obrigatorio_ausente")

    lado = None
    if profit is not None and profit > 0:
        lado = "win"
    elif profit is not None and profit < 0:
        lado = "loss"
    elif profit is not None:
        motivos.append("profit_zero_sem_lado")

    delta_settles = (n_pos - n_pre) if None not in (n_pre, n_pos) else None
    delta_settles_pos5 = (n_pos5 - n_pos) if None not in (n_pos, n_pos5) else None
    if delta_settles is not None and delta_settles != 1:
        if (delta_settles == 0
                and pre.get("contrato_aberto_presente")
                and not pos60.get("contrato_aberto_presente")):
            motivos.append("settle_orfao")
        else:
            motivos.append("delta_settles_inesperado")
    if delta_settles_pos5 is not None and delta_settles_pos5 != 0:
        motivos.append("settle_duplicado")

    credito = (saldo_pos - balance_after
               if None not in (saldo_pos, balance_after) else None)
    credito_esperado = None
    if lado == "win":
        credito_esperado = payout
    elif lado == "loss":
        credito_esperado = 0
    if (credito is not None and credito_esperado is not None
            and abs(credito - credito_esperado) > TOLERANCIA):
        motivos.append("delta_saldo_inesperado")
    if (lado is not None and stake is not None and profit is not None
            and abs((stake + profit) - credito_esperado) > TOLERANCIA):
        motivos.append("profit_inconsistente_com_payout")

    if (saldo_pos is not None and saldo_pos5 is not None
            and abs(saldo_pos5 - saldo_pos) > TOLERANCIA
            and "settle_duplicado" not in motivos):
        motivos.append("saldo_instavel_pos5m")

    if lado is not None:
        chave_certa = "wins_total" if lado == "win" else "losses_total"
        chave_errada = "losses_total" if lado == "win" else "wins_total"
        certa_pre, certa_pos = _stats(pre, chave_certa), _stats(pos60, chave_certa)
        errada_pre, errada_pos = _stats(pre, chave_errada), _stats(pos60, chave_errada)
        if None in (certa_pre, certa_pos, errada_pre, errada_pos):
            motivos.append("campo_obrigatorio_ausente")
        elif certa_pos - certa_pre != 1 or errada_pos - errada_pre != 0:
            motivos.append("stats_inconsistente")

    for leitura in (pre, pos60, pos5m):
        if leitura.get("erros_bought_unrecorded"):
            motivos.append("bought_unrecorded_presente")
            break

    motivos = sorted(set(motivos))
    return {
        "veredito": "PASS" if not motivos else "FAIL",
        "lado": lado,
        "delta_settles": delta_settles,
        "delta_settles_pos5m": delta_settles_pos5,
        "credito_saldo": round(credito, 2) if credito is not None else None,
        "credito_esperado": credito_esperado,
        "motivos": motivos,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Captura e delta do bug 16 (somente leitura, agregados).")
    parser.add_argument("--rotulo", default="leitura")
    parser.add_argument(
        "--base-dir",
        default=os.environ.get("OMNI_DAY_TRADE_HOME")
        or os.path.join(os.path.expanduser("~"), "Documents", "OmniDayTrade"))
    parser.add_argument(
        "--base-url",
        default=os.environ.get("OMNI_PANEL_URL") or "http://127.0.0.1:3100")
    parser.add_argument("--pre")
    parser.add_argument("--pos60")
    parser.add_argument("--pos5m")
    args = parser.parse_args(argv)

    if args.pre or args.pos60 or args.pos5m:
        if not (args.pre and args.pos60 and args.pos5m):
            parser.error("--pre, --pos60 e --pos5m andam juntos")
        leituras = []
        for caminho in (args.pre, args.pos60, args.pos5m):
            with open(caminho, encoding="utf-8") as arq:
                leituras.append(extrai_captura(arq.read()))
        resultado = avalia_delta(*leituras)
        print(PREFIXO_DELTA + json.dumps(resultado, ensure_ascii=False,
                                          sort_keys=True))
        return 0 if resultado["veredito"] == "PASS" else 1

    leitura = coletar(args.rotulo, args.base_dir, args.base_url.rstrip("/"))
    print(PREFIXO_CAPTURA + json.dumps(leitura, ensure_ascii=False,
                                        sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
