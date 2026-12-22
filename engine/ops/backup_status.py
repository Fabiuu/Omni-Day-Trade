"""Estado simples do backup para o painel (v22x37u).

Arquivo work_root/backup-status.json, escrito de forma atomica pelo
agendador do backup. So guarda estado, horarios e a CLASSE do erro: nunca
segredo, senha, caminho nem mensagem de excecao.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from engine.ops.linkguard import is_link

NOME = 'backup-status.json'
ATRASO_S = 36 * 3600


def _ler_bruto(work_root):
    try:
        p = Path(work_root) / NOME
        if is_link(p) or not p.is_file() or p.stat().st_size > 4096:
            return {}
        d = json.loads(p.read_text(encoding='utf-8'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def registra(work_root, *, ok, now=None, erro=None):
    now = int(time.time() if now is None else now)
    ant = _ler_bruto(work_root)
    ultimo_ok = now if ok else ant.get('ultimo_ok_ts')
    falhas = 0 if ok else int(ant.get('falhas_seguidas') or 0) + 1
    classe = None
    if not ok:
        classe = erro if isinstance(erro, str) and erro.isidentifier() else 'Erro'
        classe = classe[:64]
    dado = dict(estado='ok' if ok else 'falhou', ultima_tentativa_ts=now,
                ultimo_ok_ts=ultimo_ok, falhas_seguidas=falhas,
                erro_classe=classe)
    raiz = Path(work_root)
    raiz.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.bk-status-', dir=str(raiz))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(dado, fh, sort_keys=True)
        os.replace(tmp, raiz / NOME)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return dado


def ler(work_root, now=None):
    """Estado para o painel: ok | falhou | atrasado | sem_backup, mais
    alerta (bool) que o painel mostra como aviso."""
    now = int(time.time() if now is None else now)
    d = _ler_bruto(work_root)
    if not d:
        return dict(estado='sem_backup', alerta=False, ultimo_ok_ts=None,
                    ultima_tentativa_ts=None, falhas_seguidas=0,
                    erro_classe=None)
    estado = d.get('estado') if d.get('estado') in ('ok', 'falhou') else 'falhou'
    ultimo_ok = d.get('ultimo_ok_ts')
    if estado == 'ok' and (type(ultimo_ok) is not int
                           or now - ultimo_ok > ATRASO_S):
        estado = 'atrasado'
    return dict(estado=estado, alerta=estado in ('falhou', 'atrasado'),
                ultimo_ok_ts=ultimo_ok,
                ultima_tentativa_ts=d.get('ultima_tentativa_ts'),
                falhas_seguidas=int(d.get('falhas_seguidas') or 0),
                erro_classe=d.get('erro_classe'))


DRIVE_ARQ = 'drive-conectado.json'


def drive_estado(work_root):
    """Pacote 7 (ordem do usuario 30/11): 'conectado' se o assistente
    gravou work_root/drive-conectado.json ({"conectado": true}) depois do
    OAuth feito pelo usuario. Bug 11: instalacao legada ja tinha o
    token OAuth no cofre mas nunca ganhou o marcador (so nasce no
    autorizar novo), entao o rodape dizia Drive nao conectado com o
    card Google conectado; token no cofre e a mesma prova do OAuth,
    nao deducao de upload. Sem marcador e sem token: 'nao_conectado'.
    Nunca some do painel; este modulo nao faz OAuth nem rede."""
    try:
        p = Path(work_root) / DRIVE_ARQ
        if is_link(p) or not p.is_file() or p.stat().st_size > 1024:
            raise ValueError('sem_marcador')
        d = json.loads(p.read_text(encoding='utf-8'))
        if type(d) is dict and d.get('conectado') is True:
            return 'conectado'
    except (OSError, ValueError):
        pass
    try:
        from engine.application import drive_oauth
        if drive_oauth.tem_token():
            return 'conectado'
    except Exception as exc:
        from engine.data.saude_fontes import fallback
        fallback('backup_status.drive_estado', exc)
    return 'nao_conectado'
