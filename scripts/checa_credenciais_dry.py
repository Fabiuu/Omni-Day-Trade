"""Checa a PRESENCA das credenciais do runner do DRY (so booleano).

Saida: uma linha por credencial, 'presente' ou 'AUSENTE'. O valor NUNCA
e guardado, impresso ou logado (so bool(valor)). Sem rede. Rodar na sessao
Interactive que enxerga o Credential Manager; apagar o script depois.

Quais (nomes lidos do codigo do runner no commit indicado):
- DERIV: (ODT_CFG_SERVICE, ODT_CFG_USERNAME) do env (aceite _windows_token).
- LLM: servico ODT_CFG_LLM_SERVICE, um usuario por item de
  AI_LLM_USERNAMES_<PROVEDOR> da cadeia (env efetivo do launcher; nvidia
  cai em AI_LLM_USERNAMES / ODT_CFG_LLM_USERNAME).
- FXNEWSBIAS: constantes KEYRING_SERVICE/KEYRING_USERNAME do modulo.
- RELAY: servico ODT_CFG_RELAY, usuarios supabase_url, supabase_key,
  hmac_secret.
- GENERICOS: DerivTokenDemo, DriveToken, DriveClientSecret (CredReadW).
- BACKUP: alvo 'OmniDayTrade/BackupSenha' (CredReadW), ou a env
  OMNI_BACKUP_PASS como fallback.
Codigo de saida 0 = todas presentes, 4 = alguma AUSENTE.
"""
from __future__ import annotations

import argparse
import importlib
import os
import sys
from pathlib import Path

RELAY_SERVICO = 'ODT_CFG_RELAY'
RELAY_USUARIOS = ('supabase_url', 'supabase_key', 'hmac_secret')
BACKUP_ALVO = 'OmniDayTrade/BackupSenha'
BACKUP_ENV = 'OMNI_BACKUP_PASS'
# Alvos genericos (CredReadW, windows_credential): app instalado/Config Inicial.
GENERICOS = ('OmniDayTrade/DerivTokenDemo', 'OmniDayTrade/DriveToken',
             'OmniDayTrade/DriveClientSecret')


def _csv(txt):
    return [x.strip() for x in (txt or '').split(',') if x.strip()]


def alvos_llm(env):
    """[(servico, usuario)] das chaves LLM pela cadeia do env efetivo."""
    servico = env.get('ODT_CFG_LLM_SERVICE', '')
    out = []
    cadeia = _csv(env.get('AI_PROVIDERS_CHAIN', 'nvidia')) or ['nvidia']
    for prov in cadeia:
        suf = prov.upper()
        usuarios = _csv(env.get('AI_LLM_USERNAMES_' + suf))
        if not usuarios and prov == 'nvidia':
            usuarios = (_csv(env.get('AI_LLM_USERNAMES'))
                        or _csv(env.get('ODT_CFG_LLM_USERNAME')))
        for u in usuarios:
            out.append(('LLM/' + prov, servico, u))
    return out


def monta_alvos(env, fx_servico, fx_usuario):
    alvos = [('DERIV', env.get('ODT_CFG_SERVICE', ''),
              env.get('ODT_CFG_USERNAME', ''))]
    alvos += alvos_llm(env)
    alvos.append(('FXNEWSBIAS', fx_servico, fx_usuario))
    alvos += [('RELAY', RELAY_SERVICO, u) for u in RELAY_USUARIOS]
    return alvos


def checa(alvos, ler_vault, ler_backup, env, saida):
    """Escreve so presente/AUSENTE em saida; devolve o codigo de saida."""
    ruim = 0
    for grupo, svc, usr in alvos:
        try:
            ok = bool(svc) and bool(usr) and bool(ler_vault(svc, usr))
        except Exception:
            ok = False
        saida.write('%s %s/%s: %s\n' % (grupo, svc or '<sem servico>',
                                         usr or '<sem usuario>',
                                         'presente' if ok else 'AUSENTE'))
        ruim += 0 if ok else 1
    try:
        bk = bool(ler_backup(BACKUP_ALVO))
    except Exception:
        bk = False
    via = 'credential_manager'
    if not bk and env.get(BACKUP_ENV):
        bk, via = True, 'env_fallback'
    saida.write('BACKUP %s: %s\n' % (BACKUP_ALVO,
                                     ('presente (%s)' % via) if bk
                                     else 'AUSENTE'))
    ruim += 0 if bk else 1
    for alvo in GENERICOS:
        try:
            ok = bool(ler_backup(alvo))
        except Exception:
            ok = False
        saida.write('GENERICO %s: %s\n' % (alvo, 'presente' if ok else 'AUSENTE'))
        ruim += 0 if ok else 1
    return 4 if ruim else 0


def main(argv=None, saida=sys.stdout):
    p = argparse.ArgumentParser()
    p.add_argument('--launcher-root', required=True)
    p.add_argument('--work-root', required=True)
    a = p.parse_args(argv)
    root = str(Path(a.launcher_root).resolve())
    if root not in sys.path:
        sys.path.insert(0, root)
    aqui = str(Path(__file__).resolve().parent)
    if aqui not in sys.path:
        sys.path.insert(0, aqui)
    import dry_env_efetivo as de
    env = de.env_do_launcher(a.launcher_root, a.work_root, dict(os.environ))
    fx = importlib.import_module('engine.data.fxnewsbias_fetch')
    from keyring.backends.Windows import WinVaultKeyring
    kr = WinVaultKeyring()
    from engine.application import windows_credential as wc
    alvos = monta_alvos(env, fx.KEYRING_SERVICE, fx.KEYRING_USERNAME)
    return checa(alvos, kr.get_password, wc.ler_credencial, env, saida)


if __name__ == '__main__':
    sys.exit(main())
