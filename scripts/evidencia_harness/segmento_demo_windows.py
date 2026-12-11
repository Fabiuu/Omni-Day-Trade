"""Adaptador do launcher instalado para um segmento CI exclusivamente DEMO."""
import argparse
import hashlib
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def janela(valor, minutos, agora):
    if not valor.endswith('Z'):
        raise ValueError('janela_utc_obrigatoria')
    inicio = int(datetime.fromisoformat(valor).timestamp())
    if inicio % 900 or minutos not in (15, 210) or not -300 <= inicio - agora <= 1800:
        raise ValueError('janela_fora_da_grade_ou_dos_limites')
    return inicio, inicio + minutos * 60


def checkpoint(path, *, build, exe, inicio, fim, parte, totais):
    obj = dict(schema=1, build=build, exe_sha256=exe, inicio_utc=inicio,
               fim_utc=fim, parte=parte, totais=totais)
    raw = (json.dumps(obj, sort_keys=True, separators=(',', ':')) + '\n').encode()
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def valida_checkpoint(path, esperado, build, exe, inicio):
    raw = path.read_bytes()
    if len(raw) > 4096 or hashlib.sha256(raw).hexdigest() != esperado:
        raise ValueError('checkpoint_invalido')
    obj = json.loads(raw)
    if (set(obj) != {'schema', 'build', 'exe_sha256', 'inicio_utc', 'fim_utc', 'parte', 'totais'}
            or obj['schema'] != 1 or obj['parte'] != 'A' or obj['build'] != build
            or obj['exe_sha256'] != exe or type(obj['fim_utc']) is not int
            or type(obj['inicio_utc']) is not int or obj['fim_utc'] - obj['inicio_utc'] != 210 * 60
            or obj['fim_utc'] > inicio or set(obj['totais']) != {'settled', 'resolved_no_buy'}
            or any(type(v) is not int or v < 0 for v in obj['totais'].values())):
        raise ValueError('checkpoint_nao_corresponde_ao_segmento')


def le_totais(db):
    with sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True) as conn:
        if conn.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise ValueError('sqlite_inconsistente')
        totais = {'settled': 0, 'resolved_no_buy': 0}
        for estado, n in conn.execute('SELECT state, count(*) FROM order_intents GROUP BY state'):
            if estado not in totais:
                raise ValueError('intent_nao_terminal')
            totais[estado] = n
        return totais


def run(args):
    raiz = args.install.resolve()
    sys.path.insert(0, str(raiz / 'app'))
    from engine.application import omni_app_bootstrap as boot
    from engine.application import windows_credential as cred
    from engine.api.config_local import derivar_loginid_demo
    from scripts import launcher_demo_continuo as launcher

    if os.environ.get('OMNI_VALIDACAO_AMBIENTE') != 'demo':
        raise ValueError('ambiente_nao_demo')
    if (raiz / 'COMMIT').read_text().strip() != args.build:
        raise ValueError('build_instalado_diverge')
    inicio, fim = janela(args.janela, 15 if args.ensaio else 210, time.time())
    if args.parte == 'B':
        if args.ensaio or not args.anterior or not args.hash_anterior:
            raise ValueError('parte_b_exige_checkpoint_a')
        valida_checkpoint(args.anterior, args.hash_anterior, args.build, args.exe_sha, inicio)
    if (raiz / 'data' / 'omni.db').exists() or (raiz / 'work' / 'config' / 'real.json').exists():
        raise ValueError('instalacao_nao_limpa')

    token = os.environ.pop('ODT_CI_DEMO_TOKEN', '')
    llm = os.environ.pop('ODT_CI_LLM_FREE', '')
    if not token or not llm:
        raise ValueError('credencial_dedicada_ausente')
    # Validador existente consulta a API para exigir conta demo/USD/ativa.
    pin = derivar_loginid_demo(token, env={})
    os.environ['AI_PROVIDERS_CHAIN'] = 'nvidia'
    os.environ['AI_MODELS'] = 'nvidia/nemotron-3-ultra-550b-a55b'
    os.environ['AI_LLM_USERNAMES'] = boot.USUARIO_LLM_FIXO
    chaves = ((boot.ALVO_TOKEN, boot.USUARIO_TOKEN, token),
              (boot.alvo_composto_credencial(boot.SERVICO_LLM_FIXO, boot.USUARIO_LLM_FIXO),
               boot.USUARIO_LLM_FIXO, llm))
    gravadas = []
    try:
        for alvo, usuario, segredo in chaves:
            cred.gravar_credencial(alvo, usuario, segredo)
            gravadas.append(alvo)
        plano = boot.montar_plano(raiz, validar=lambda _: {'loginid': pin})
        # Inicia dentro da borda anterior, para a primeira borda alvo
        # ser exatamente a selecionada (inclusive no ensaio de 15 min).
        pausa = inicio - 120 - time.time()
        if pausa > 0:
            time.sleep(pausa)
        if time.time() > inicio - 60:
            raise ValueError('janela_perdida')
        limite = datetime.fromtimestamp(fim, timezone.utc).isoformat()
        status = launcher.main(plano['motor'][2:] + ['--deadline-abs', limite])
        if status != 'corte_variante':
            raise ValueError('segmento_sem_encerramento_limpo')
        totais = le_totais(raiz / 'data' / 'omni.db')
        args.out.mkdir(parents=True, exist_ok=True)
        print(checkpoint(args.out / 'checkpoint.json', build=args.build, exe=args.exe_sha,
                         inicio=inicio, fim=fim, parte=args.parte, totais=totais))
    finally:
        for alvo in gravadas:
            cred.apagar_credencial(alvo)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--install', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--build', required=True)
    p.add_argument('--exe-sha', required=True)
    p.add_argument('--janela', required=True)
    p.add_argument('--parte', choices=['A', 'B'], required=True)
    p.add_argument('--ensaio', action='store_true')
    p.add_argument('--anterior', type=Path)
    p.add_argument('--hash-anterior')
    args = p.parse_args()
    try:
        run(args)
    except Exception as exc:
        # Nunca ecoa mensagens de excecao, que podem conter dados da conta.
        print(f'SEGMENTO_DEMO_FALHOU: {type(exc).__name__}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
