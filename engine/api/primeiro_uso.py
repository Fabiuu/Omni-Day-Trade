"""Primeiro uso: liga a Configuracao Inicial ao gate de provas (SetupState).

O GET de status e montado sempre pelo painel local
(engine.api.painel_readonly.create_app), sem chave escondida: e ele que
alimenta o aviso visivel de primeira vez na tela principal. As rotas de
ESCRITA seguem registradas por config_local.add_rotas, so com
OMNIDAYT_CONFIG_LOCAL=1 no app local instalado e bind loopback. Nada
aqui faz rede nem toca em ordem/REAL; o modo padrao segue DEMO.

- GET  /config/primeiro-uso/status: estado de cada etapa. Segredos so como
  presente/ausente; o que tem prova vem do SetupState. Traz tambem
  mostrar_assistente (assistente ainda nao concluido), a rota do
  assistente e o modo padrao DEMO, para a tela principal mostrar a
  entrada sem depender de engrenagem nem de env.
- POST /config/primeiro-uso/teste-restore: cria um backup de AMOSTRA
  sintetica com a senha de recuperacao do usuario e restaura em pasta
  temporaria isolada; so se a copia restaurada for identica marca
  backup_recovery=ok. Nenhum dado ativo e lido, escrito ou apagado; a
  pasta temporaria criada aqui e removida ao fim.
- POST /config/primeiro-uso/termos: termos_cboe=ok SOMENTE com aceite
  explicito do usuario (aceito exatamente true).
Imports pesados (backup) so dentro dos handlers.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request

_ALVO_TOKEN = 'OmniDayTrade/DerivTokenDemo'
_ALVO_BACKUP = 'OmniDayTrade/BackupSenha'


def _root() -> Path:
    raiz = os.getenv('OMNIDAYT_FOREX_ROOT') or ''
    if not raiz:
        raise HTTPException(503, 'work_root_indisponivel')
    return Path(raiz)


def _estado():
    from engine.ops.setup_state import SetupState
    return SetupState(_root() / 'setup-state.json')


def _concluida() -> bool:
    # Preferencia nao-secreta gravada pelo botao Finalizar da
    # Configuracao Inicial (config-local.json). Ausente, ilegivel ou
    # tipo errado = nao concluida (o aviso continua visivel).
    try:
        dados = json.loads(
            (_root() / 'config-local.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    return isinstance(dados, dict) and dados.get('concluida') is True


def _tem(cred, alvo):
    try:
        return cred.ler_credencial(alvo) is not None
    except RuntimeError:
        return None


def _teste_restore(raiz: Path, now: int) -> str:
    """Devolve 'ok' ou um codigo de falha [a-z0-9_]."""
    import shutil
    import tempfile
    from engine.ops import backup as bk
    try:
        bk._password()
    except ValueError:
        return 'senha_backup_ausente'
    tmp = Path(tempfile.mkdtemp(prefix='.primeiro-uso-teste-', dir=str(raiz)))
    try:
        dados = tmp / 'dados'
        dados.mkdir()
        amostra = dados / 'amostra.txt'
        corpo = ('omni primeiro uso %d\n' % now).encode() * 200
        amostra.write_bytes(corpo)
        r = bk.create_backup([amostra], tmp, tmp / 'out', now=now,
                             destination='local')
        v = bk.verify_restore(tmp / 'out' / r['file'], tmp, tmp / 'rest')
        if v.get('verified') is not True:
            return 'restore_nao_verificado'
        voltou = tmp / 'rest' / 'dados' / 'amostra.txt'
        if not voltou.is_file() or (hashlib.sha256(voltou.read_bytes())
                                    .digest()
                                    != hashlib.sha256(corpo).digest()):
            return 'restore_conteudo_diferente'
        return 'ok'
    except (ValueError, OSError, KeyError):
        return 'restore_falhou'
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def add_rota_status(app: FastAPI) -> None:
    """So o GET de status (leitura): montado sempre pelo painel local,
    sem OMNIDAYT_CONFIG_LOCAL, para o assistente de primeira vez ser
    visivel na tela principal. Nenhuma escrita entra por aqui."""
    from engine.application import windows_credential as cred

    @app.get('/config/primeiro-uso/status')
    def status_primeiro_uso() -> dict:
        etapas = _estado().status()
        pronto = all(e.get('status') == 'ok' and 'proof' in e
                     for e in etapas.values())
        concluida = _concluida()
        return {
            'etapas': etapas,
            'sinais': {
                'token_demo_no_cofre': _tem(cred, _ALVO_TOKEN),
                'senha_backup_no_cofre': _tem(cred, _ALVO_BACKUP),
            },
            'pronto': pronto,
            'concluida': concluida,
            'mostrar_assistente': not concluida and not pronto,
            'rota_assistente': '/config',
            'modo_padrao': 'DEMO',
        }


def add_rotas(app: FastAPI) -> None:
    """Status + escritas do primeiro uso (app local instalado)."""
    add_rota_status(app)

    @app.post('/config/primeiro-uso/teste-restore')
    def teste_restore() -> dict:
        now = int(time.time())
        codigo = _teste_restore(_root(), now)
        est = _estado()
        if codigo == 'ok':
            est.mark('backup_recovery', 'ok',
                     proof='restore_verificado_em_teste', now=now)
            return {'ok': True}
        est.mark('backup_recovery', 'falha', reason=codigo, now=now)
        return {'ok': False, 'motivo': codigo}

    @app.post('/config/primeiro-uso/termos')
    async def aceitar_termos(request: Request) -> dict:
        try:
            corpo = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HTTPException(422, 'corpo_json_invalido') from None
        now = int(time.time())
        est = _estado()
        if not (isinstance(corpo, dict) and corpo.get('aceito') is True):
            est.mark('termos_cboe', 'falha', reason='termos_nao_aceitos',
                     now=now)
            return {'ok': False, 'motivo': 'termos_nao_aceitos'}
        est.mark('termos_cboe', 'ok', proof='termos_aceitos_usuario',
                 now=now)
        return {'ok': True}
