"""Cruzamento read-only da divergencia de reconnect do TRIAL x producao.

Issue #274 (decisao registrada 09/12): o trial e a producao usam a
MESMA conta DEMO; o gate pos-reconnect do runner (_post_reconnect_gate,
INTOCAVEL) ve um contrato aberto da producao como desconhecido e HALTa
com manual_review_reconnect_diverged. O CONTROLADOR do ensaio chama
este script nesse desfecho:

- portfolio DEMO (somente leitura, via DemoReadOnlySession) -> ids de
  contratos abertos no broker AGORA;
- omni.db da PRODUCAO (sqlite read-only, NUNCA escrita) -> contract_ids
  que a producao conhece;
- 100% dos contratos abertos casados com a producao => rc 0 e
  resultado 'esperado_sem_fix' (controlador relanca o trial na hora);
- qualquer contrato sem casamento => rc 3 e 'halt_real' (para tudo);
- sonda/banco ilegiveis => rc 1/3, SEMPRE fail-closed pra halt_real.

Portfolio VAZIO no cruzamento (contrato da producao liquidou entre a
divergencia e o cruzamento): nada aberto contradiz a memoria do trial
e a guarda do runner segue protegendo cada reconnect; sai como
'esperado_sem_fix' com detalhe 'portfolio_vazio'.

NUNCA loga segredo: service/username/pin vem de env, a chave vai direto
do CredMan pro authorize. Ids de contrato NAO sao segredo (ja aparecem
no cycle-log).

Modo offline (diagnostico/teste): ODT_CRUZA_PORTFOLIO_JSON com caminho
de um JSON {"contracts": [{"contract_id": ...}]} pula a rede.
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys

_TIMEOUT_S = 20


def _ids_do_portfolio(obj):
    """Ids int de um objeto portfolio; qualquer item malformado = erro."""
    if type(obj) is not dict or type(obj.get('contracts')) is not list:
        raise ValueError('portfolio_malformado')
    ids = set()
    for c in obj['contracts']:
        if type(c) is not dict or type(c.get('contract_id')) is not int:
            raise ValueError('contrato_malformado')
        ids.add(c['contract_id'])
    return ids


def _ids_da_producao(db_path, *, db_connect=None):
    """contract_ids conhecidos pela producao (leitura read-only)."""
    if db_connect is None:
        def db_connect(p):
            return sqlite3.connect('file:' + p + '?mode=ro', uri=True)
    conn = db_connect(db_path)
    try:
        rows = conn.execute(
            "SELECT DISTINCT contract_id FROM order_intents"
            " WHERE contract_id IS NOT NULL").fetchall()
    finally:
        conn.close()
    return {r[0] for r in rows if type(r[0]) is int}


async def _portfolio_ids(session_cls, keyring_get, service, username, pin):
    async def token_provider():
        return keyring_get(service, username)

    session = session_cls(token_provider=token_provider,
                          account_pin=pin, expected_environment='demo')
    try:
        await asyncio.wait_for(session.connect_and_verify(), _TIMEOUT_S)
        raw, _rid = await asyncio.wait_for(session._portfolio_message(),
                                           _TIMEOUT_S)
        return _ids_do_portfolio(json.loads(raw).get('portfolio'))
    finally:
        try:
            await asyncio.wait_for(session.close(), 6)
        except Exception:
            pass


def main(env, *, session_cls=None, keyring_get=None, out=print,
         db_connect=None) -> int:
    service = env.get('ODT_CRUZA_SERVICE')
    username = env.get('ODT_CRUZA_USERNAME')
    pin = env.get('ODT_CRUZA_PIN')
    db_path = env.get('ODT_CRUZA_DB_PRODUCAO')
    snapshot = (env.get('ODT_CRUZA_PORTFOLIO_JSON') or '').strip()
    if (type(db_path) is not str or not db_path
            or (not snapshot and not all(
                type(v) is str and v for v in (service, username, pin)))):
        out(json.dumps({'resultado': 'halt_real', 'detalhe':
                        'entrada_invalida'}, sort_keys=True))
        return 2
    try:
        ids_prod = _ids_da_producao(db_path, db_connect=db_connect)
    except Exception:
        out(json.dumps({'resultado': 'halt_real', 'detalhe':
                        'db_producao_ilegivel'}, sort_keys=True))
        return 3
    try:
        if snapshot:
            with open(snapshot, 'r', encoding='utf-8') as fh:
                ids_broker = _ids_do_portfolio(json.load(fh))
        else:
            if session_cls is None:
                from engine.data.deriv_demo_readonly import (
                    DemoReadOnlySession)
                session_cls = DemoReadOnlySession
            if keyring_get is None:
                def keyring_get(service_name, user_name):
                    from keyring.backends.Windows import WinVaultKeyring
                    return WinVaultKeyring().get_password(service_name,
                                                          user_name)
            ids_broker = asyncio.run(_portfolio_ids(
                session_cls, keyring_get, service, username, pin))
    except Exception as exc:
        # Sonda falhou: leitura NAO confiavel — fail-closed.
        out(json.dumps({'resultado': 'halt_real',
                        'detalhe': 'sonda_falhou',
                        'classe': type(exc).__name__}, sort_keys=True))
        return 1
    desconhecidos = sorted(ids_broker - ids_prod)
    if desconhecidos:
        out(json.dumps({'resultado': 'halt_real',
                        'detalhe': 'contrato_sem_casamento',
                        'portfolio_n': len(ids_broker),
                        'desconhecidos': desconhecidos[:10]},
                       sort_keys=True))
        return 3
    out(json.dumps({'resultado': 'esperado_sem_fix',
                    'detalhe': ('portfolio_vazio' if not ids_broker
                                else 'casado_total'),
                    'portfolio_n': len(ids_broker),
                    'casados': len(ids_broker)}, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main(os.environ))
