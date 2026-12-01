"""Guarda o token do repo privado no Credential Manager do Windows.

O token e lido com getpass (sem eco), vai direto para o cofre e NUNCA para
arquivo, argumento de linha de comando, env ou log. Rodar uma vez, na maquina
do host, com o python do embed. Roda do diretorio raiz do payload.
"""
from __future__ import annotations

import getpass
import sys
from pathlib import Path

import update_inplace as ui


def guarda(ler_segredo, gravar):
    token = (ler_segredo() or '').strip()
    if not token:
        raise ui.UpdateError('token_vazio')
    gravar(ui.SERVICO_TOKEN_REPO, ui.USUARIO_TOKEN_REPO, token)


def main():
    app = Path(__file__).resolve().parent / 'app'
    sys.path.insert(0, str(app))
    try:
        from engine.application import windows_credential as cred
        guarda(lambda: getpass.getpass('Token do repo (nao aparece): '),
               cred.gravar_credencial)
    except ui.UpdateError as exc:
        print('guarda_token_repo: %s' % exc)
        return 1
    except Exception as exc:
        print('guarda_token_repo: falhou (%s)' % exc.__class__.__name__)
        return 1
    print('TOKEN_NO_COFRE %s' % ui.SERVICO_TOKEN_REPO)
    return 0


if __name__ == '__main__':
    sys.exit(main())
