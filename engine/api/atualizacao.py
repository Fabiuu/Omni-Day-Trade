"""Atualizacao 1 clique pelo painel: botao visivel dispara o updater
existente (installer/updater.py, modo zip), sem baixar nem executar
codigo por conta propria.

- GET  /config/atualizacao/status: somente leitura, montado sempre
  pelo painel local (sem chave escondida). Le work/update-disponivel.json
  (gravado pela checagem periodica da bandeja, --checar) e so declara
  disponivel com status/versoes validos e versao estritamente maior
  que a atual; arquivo ausente, invalido ou velho = sem atualizacao.
- POST /config/atualizacao/instalar: escrita, registrada somente por
  config_local.add_rotas (OMNIDAYT_CONFIG_LOCAL=1 e bind loopback).
  Um clique no botao = um POST com {"confirmar": true}; o cliente nao
  escolhe versao, caminho, repo nem modo. O servidor relê o arquivo
  de disponibilidade, prova o layout instalado (work/ ao lado de
  updater.py, VERSION e python/pythonw.exe) e dispara exatamente o
  mesmo comando fixo do menu da bandeja e do atalho do instalador:
  pythonw updater.py --install-dir <instalacao> --modo zip, sem shell.
  Quem baixa e o updater: token so do cofre, sha256 do zip conferido
  contra o SHA256SUMS antes de aplicar, backup e rollback no
  update_inplace, hooks parar/iniciar/smoke obrigatorios. Sem layout
  provado ou sem atualizacao valida, recusa (fail-closed) e nada roda.
  Clique repetido em seguida recebe 409, sem disparar de novo.
Nada aqui toca em ordem, modo DEMO/REAL ou arquivo de modo: atualizar
nunca troca o modo.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request

_ARQ_DISPONIVEL = 'update-disponivel.json'
_VERSAO_RE = re.compile(r'^(\d+)\.(\d+)\.(\d+)$')
# Janela anti clique repetido: o updater para e religa o app; um
# segundo disparo na mesma janela so competiria com o primeiro.
_JANELA_S = 600
# Canal oficial de release (decisao explicita de lancamento publico):
# padrao documentado, trocavel pelo usuario na engrenagem
# (preferencia updater_repo em config-local.json, formato dono/repo).
# Nenhuma conta/infra pessoal e necessaria para atualizar.
REPO_OFICIAL = 'Fabiuu/Omni-Day-Trade'
_REPO_RE = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')


def _repo_configurado(root: Path) -> str:
    try:
        dados = json.loads(
            (root / 'config-local.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return REPO_OFICIAL
    repo = dados.get('updater_repo') if isinstance(dados, dict) else None
    if isinstance(repo, str) and _REPO_RE.match(repo):
        return repo
    return REPO_OFICIAL
_trava = threading.Lock()
_ultimo_disparo = float('-inf')


def _root() -> Path:
    raiz = os.getenv('OMNIDAYT_FOREX_ROOT') or ''
    if not raiz:
        raise HTTPException(503, 'work_root_indisponivel')
    return Path(raiz)


def _versao(texto):
    if not isinstance(texto, str):
        return None
    m = _VERSAO_RE.match(texto.strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _disponivel(root: Path):
    """(versao_nova, versao_atual) validas ou None. Fail-closed:
    qualquer desvio de formato/ordem vira sem atualizacao."""
    try:
        dados = json.loads(
            (root / _ARQ_DISPONIVEL).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(dados, dict) or dados.get('status') != 'disponivel':
        return None
    nova = _versao(dados.get('versao'))
    atual = _versao(dados.get('atual'))
    if nova is None or atual is None or nova <= atual:
        return None
    return ('%d.%d.%d' % nova, '%d.%d.%d' % atual)


def _layout_instalado(root: Path):
    """Pasta de instalacao provada ou None: work/ e filho direto da
    instalacao, que precisa ter updater.py, VERSION e o pythonw do
    payload. Fora do app instalado nao ha o que disparar."""
    if root.name != 'work':
        return None
    instalacao = root.parent
    if not (instalacao / 'updater.py').is_file():
        return None
    if not (instalacao / 'VERSION').is_file():
        return None
    if not (instalacao / 'python' / 'pythonw.exe').is_file():
        return None
    return instalacao


def _disparar(comando, cwd):
    """Unico ponto de disparo (trocavel em teste): argv fixo, sem
    shell, sem herdar stdin/stdout do painel."""
    kwargs = {'cwd': str(cwd), 'stdin': subprocess.DEVNULL,
              'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL,
              'close_fds': True}
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    if flags:
        kwargs['creationflags'] = flags
    subprocess.Popen(comando, **kwargs)


def _status(root: Path) -> dict:
    achado = _disponivel(root)
    if achado is None:
        return {'disponivel': False, 'versao': None, 'atual': None,
                'pode_atualizar': False}
    return {'disponivel': True, 'versao': achado[0], 'atual': achado[1],
            'pode_atualizar': _layout_instalado(root) is not None}


def add_rota_status(app: FastAPI) -> None:
    """So o GET de status (leitura): montado sempre pelo painel local,
    para o botao ser visivel na tela principal. Nenhuma escrita aqui."""

    @app.get('/config/atualizacao/status')
    def status_atualizacao() -> dict:
        return _status(_root())


def add_rotas(app: FastAPI) -> None:
    """Status + disparo 1 clique (app local instalado, gated)."""
    add_rota_status(app)

    @app.post('/config/atualizacao/instalar')
    async def instalar_atualizacao(request: Request) -> dict:
        global _ultimo_disparo
        try:
            corpo = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HTTPException(422, 'corpo_json_invalido') from None
        if corpo != {'confirmar': True}:
            raise HTTPException(422, 'confirmacao_invalida')
        root = _root()
        achado = _disponivel(root)
        if achado is None:
            raise HTTPException(409, 'sem_atualizacao_disponivel')
        instalacao = _layout_instalado(root)
        if instalacao is None:
            raise HTTPException(503, 'layout_instalado_ausente')
        with _trava:
            agora = time.monotonic()
            if agora - _ultimo_disparo < _JANELA_S:
                raise HTTPException(409, 'atualizacao_ja_disparada')
            comando = [str(instalacao / 'python' / 'pythonw.exe'),
                       str(instalacao / 'updater.py'),
                       '--install-dir', str(instalacao),
                       '--modo', 'zip',
                       '--repo', _repo_configurado(root)]
            try:
                _disparar(comando, instalacao)
            except OSError:
                raise HTTPException(
                    503, 'falha_ao_disparar_updater') from None
            _ultimo_disparo = agora
        return {'ok': True, 'versao': achado[0], 'atual': achado[1]}
