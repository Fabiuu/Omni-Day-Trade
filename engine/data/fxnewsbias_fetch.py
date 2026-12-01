"""Fetcher do FXNewsBias (o dono 27/11, ordem 'ativar tudo').

GET https://fxnewsbias.com/api/v1/sentiment com Bearer (a chave vem de
uma funcao/env do chamador e NUNCA e gravada, logada ou posta na URL).
Free tier: 25 req/dia, dado 3 h atras. Cadencia minima de 3 h entre
buscas (8/dia) e parada em 401/403/429 (cooldown 6 h). O JSON so e
gravado (atomico) se passar no parser do repo. Escreve o resultado no
painel de saude (fonte 'fxnewsbias', limiar 3 h). Nunca levanta."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

URL = 'https://fxnewsbias.com/api/v1/sentiment'
MIN_INTERVALO_S = 3 * 3600.0
COOLDOWN_S = 6 * 3600.0
MAX_BYTES = 262144
_ESTADO = 'fxnewsbias-estado.json'


def _estado(pasta):
    try:
        d = json.loads((Path(pasta) / _ESTADO).read_text(encoding='utf-8'))
        return d if type(d) is dict else {}
    except Exception:
        return {}


def _grava_estado(pasta, d):
    try:
        (Path(pasta) / _ESTADO).write_text(
            json.dumps(d, allow_nan=False, sort_keys=True), encoding='utf-8')
    except Exception:
        pass


def _http(url, chave, timeout_s=8.0):
    """(status, bytes|None); status 0 em falha de rede."""
    try:
        req = urllib.request.Request(url, headers={
            'Authorization': 'Bearer ' + chave, 'Accept': 'application/json'})
        with urllib.request.urlopen(req, timeout=timeout_s) as r:
            return r.status, r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception:
        return 0, None


def busca_e_grava(pasta, chave, *, agora=None, http=None, work_root=None):
    """Retorna 'ok' | 'cedo' | 'cooldown' | 'sem_chave' | 'erro_http' |
    'invalido'. Grava <pasta>/fxnewsbias.json atomico so se valido."""
    try:
        t = time.time() if agora is None else float(agora)
        pasta = Path(pasta)
        pasta.mkdir(parents=True, exist_ok=True)
        est = _estado(pasta)
        if type(chave) is not str or not chave.strip():
            return 'sem_chave'
        if t < float(est.get('cooldown_ate', 0) or 0):
            return 'cooldown'
        if t - float(est.get('ultima_busca', 0) or 0) < MIN_INTERVALO_S:
            return 'cedo'
        est['ultima_busca'] = t
        status, corpo = (http or _http)(URL, chave.strip())
        saude = None
        try:
            from engine.data.saude_fontes import registra as saude
        except Exception:
            saude = None

        def _s(ok, erro=None):
            if saude and work_root is not None:
                saude(work_root, 'fxnewsbias', ok, erro, agora=t)
        if status in (401, 403, 429):
            est['cooldown_ate'] = t + COOLDOWN_S
            _grava_estado(pasta, est)
            _s(False, 'http %s' % status)
            return 'erro_http'
        if status != 200 or not corpo or len(corpo) > MAX_BYTES:
            _grava_estado(pasta, est)
            _s(False, 'http %s' % status)
            return 'erro_http'
        try:
            from engine.data.forex_sentiment import parse_fxnewsbias_json
            parse_fxnewsbias_json(corpo.decode('utf-8'), source_url=URL)
        except Exception:
            _grava_estado(pasta, est)
            _s(False, 'json invalido')
            return 'invalido'
        tmp = pasta / 'fxnewsbias.json.tmp'
        tmp.write_bytes(corpo)
        os.replace(tmp, pasta / 'fxnewsbias.json')
        est.pop('cooldown_ate', None)
        _grava_estado(pasta, est)
        _s(True)
        return 'ok'
    except Exception:
        return 'erro_http'


# Windows Credential Manager (mesmo padrao das chaves LLM do runner:
# keyring WinVaultKeyring.get_password(service, username)).
KEYRING_SERVICE = 'omni-day-trade-fxnewsbias'
KEYRING_USERNAME = 'fxnewsbias-api-key'


def chave_credential_manager(*, getter=None):
    """Chave do Credential Manager ou None (ausente/erro/nao-Windows).
    Nunca levanta, nunca loga o valor."""
    try:
        if getter is None:
            from keyring.backends.Windows import WinVaultKeyring
            getter = WinVaultKeyring().get_password
        v = getter(KEYRING_SERVICE, KEYRING_USERNAME)
        return v.strip() if type(v) is str and v.strip() else None
    except Exception:
        return None


def ciclo(pasta, work_root, *, agora=None, getter=None, http=None):
    """Um passo do news runtime: le a chave, busca se for hora. Chave
    ausente = alerta no painel (fonte 'fxnewsbias', FALHA 'chave ausente')."""
    chave = chave_credential_manager(getter=getter)
    if chave is None:
        try:
            from engine.data.saude_fontes import registra
            registra(work_root, 'fxnewsbias', False, 'chave ausente no '
                     'Credential Manager', agora=agora)
        except Exception:
            pass
        return 'sem_chave'
    return busca_e_grava(pasta, chave, agora=agora, http=http,
                         work_root=work_root)
