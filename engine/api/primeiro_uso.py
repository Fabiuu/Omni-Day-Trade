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
- POST /config/primeiro-uso/diagnostico-offline: roda os diagnosticos
  offline de setup_checks (lote A): sinal local nunca vira ok nem
  rebaixa etapa ja provada; falha local marca indisponivel com o codigo.
As escritas de prova delegam ao first_use_flow (lote A): etapa so vira
ok com prova do objetivo, nunca por sinal local.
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
# bug 11: alvo composto do keyring (usuario@servico), o que o runner
# le; legado pode ter o token so nele (relay autenticado, tela nao).
_ALVO_TOKEN_COMPOSTO = 'deriv-demo@' + _ALVO_TOKEN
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


def _tem_token_demo(cred):
    # True se qualquer alvo tem; None so se nenhum provou e algum
    # ficou ilegivel (sinal indisponivel, nao ausencia provada).
    sinais = [_tem(cred, _ALVO_TOKEN), _tem(cred, _ALVO_TOKEN_COMPOSTO)]
    if any(s is True for s in sinais):
        return True
    return None if any(s is None for s in sinais) else False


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
        estado = _estado()
        etapas = estado.status()
        pronto = estado.ready()  # google opcional nao bloqueia
        concluida = _concluida()
        return {
            'etapas': etapas,
            'sinais': {
                'token_demo_no_cofre': _tem_token_demo(cred),
                'senha_backup_no_cofre': _tem(cred, _ALVO_BACKUP),
            },
            'pronto': pronto,
            # bug 11: concluida=true com etapa obrigatoria pendente
            # nao pode parecer tudo pronto; a lista expoe o furo
            # para a tela mostrar pendentes junto do concluida.
            'etapas_pendentes': estado.pending(),
            'concluida': concluida,
            # lacuna primeiro uso: concluida legada com etapa
            # obrigatoria pendente nao esconde o assistente
            'mostrar_assistente': not pronto,
            'rota_assistente': '/config',
            'modo_padrao': 'DEMO',
            'etapas_obrigatorias': ['deriv_demo', 'api_keys',
                                    'backup_recovery', 'termos_cboe'],
            'etapas_opcionais': ['google'],
            'armazenamento_padrao': 'sqlite_local',
            'relay_online_opcional': True,
        }


def add_rotas(app: FastAPI) -> None:
    """Status + escritas do primeiro uso (app local instalado)."""
    add_rota_status(app)

    @app.post('/config/primeiro-uso/teste-restore')
    def teste_restore() -> dict:
        from engine.ops.first_use_flow import run_first_use
        now = int(time.time())
        codigo = _teste_restore(_root(), now)
        # lote A: a prova passa pelo first_use_flow; codigo de falha
        # especifico atravessa como motivo, sem virar ok
        out = run_first_use(
            _estado(),
            backup_verifier=lambda: True if codigo == 'ok' else codigo,
            now=now)
        if out['backup_recovery'] == 'ok':
            return {'ok': True}
        return {'ok': False, 'motivo': out['backup_recovery']}

    @app.post('/config/primeiro-uso/termos')
    async def aceitar_termos(request: Request) -> dict:
        from engine.ops.first_use_flow import run_first_use
        try:
            corpo = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HTTPException(422, 'corpo_json_invalido') from None
        now = int(time.time())
        # lote A: aceite explicito e a prova do objetivo no fluxo
        out = run_first_use(
            _estado(),
            terms_accept=lambda: isinstance(corpo, dict)
            and corpo.get('aceito') is True,
            now=now)
        if out['termos_cboe'] == 'ok':
            return {'ok': True}
        return {'ok': False, 'motivo': out['termos_cboe']}

    @app.post('/config/primeiro-uso/diagnostico-offline')
    def diagnostico_offline() -> dict:
        from engine.ops.setup_checks import run_offline_checks
        now = int(time.time())
        est = _estado()
        # lote A: diagnostico local nunca promove a ok nem rebaixa
        # etapa ja provada; so marca indisponivel/pendente com codigo
        diagnosticos = run_offline_checks(_root(), est, now=now)
        return {'diagnosticos': diagnosticos,
                'etapas': est.status(),
                'pronto': est.ready()}
