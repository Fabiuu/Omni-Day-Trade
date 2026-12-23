"""Migracao segura de update: arquiva legado sem apagar, sem afrouxar gate.

Cobre os residuos que um update por cima preserva e que barravam o
motor sem caminho de revisao (bugs 1, 2 e 7):

- HALT_SISTEMA de motivo migravel (terminal_sem_prova, gate_evidencia,
  intents_manual_review) so sai do caminho por ARQUIVAMENTO (move para
  work/arquivo-migracao/ com manifesto de hashes e provas), nunca por
  remocao. Quem chama precisa provar ANTES: evidencia DRY valida do
  commit atual e audit do banco limpo (boot) ou confirmacao explicita
  do dono com audit estrito limpo (revisao na interface local).
  STOP/STOP_DONO do dono nunca sao tocados e a presenca deles bloqueia
  qualquer arquivamento. Motivo fora da lista fechada nao migra.
- Evidencia DRY legada e copiada para o arquivo de migracao (o
  original fica onde esta; o gate continua reprovando ate existir
  evidencia valida do commit atual). Idempotente pelo hash do
  manifesto. Bug 17: a copia sozinha nao migrava nada e o gerador
  da evidencia nova nao tinha chamador automatico; a pre-checagem
  daqui (evidencia_precisa_migracao) alimenta o plano do bootstrap
  e a bandeja gera a evidencia do commit/conta atuais sozinha,
  sem afrouxar o gate profundo do launcher.
- Setup de usuario antigo: config local existente com uso anterior
  provado (banco de dados presente, termos aceitos ou etapa ja
  provada) + token DEMO validado na corretora + rotulo de chave de IA
  resolvido marca a configuracao como concluida, preservando todas as
  preferencias e o cofre. Etapa so vira ok com prova do objetivo:
  deriv_demo pela validacao DEMO ja feita por quem chama,
  termos_cboe pelo aceite ja gravado, google pelo Drive ja
  conectado e backup_recovery pela restauracao ja verificada na
  saude (parcial bug 11, mesmo com a config ja concluida);
  api_keys so com presenca de chave LLM no cofre provada por quem
  chama (booleano, sem valor); rotulo resolvido sozinho nao prova.
- Modo padrao segue DEMO: nada aqui le ou grava modo REAL, ordem,
  token ou segredo.
"""
from __future__ import annotations

import hashlib
from contextlib import closing
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path

from engine.ops.linkguard import is_link

MOTIVOS_HALT_MIGRAVEIS = frozenset({
    'terminal_sem_prova',
    'gate_evidencia',
    'intents_manual_review',
})
_CODIGO_RE = re.compile(r'^[a-z_]{1,80}$')
_PROVA_RE = re.compile(r'^[a-z0-9_]{1,64}$')
_SHA256_RE = re.compile(r'^[0-9a-f]{64}$')
_MAX_HALT_BYTES = 8192
_MAX_MANIFESTO_BYTES = 1024 * 1024
_PASTA_ARQUIVO = 'arquivo-migracao'
_ESTADOS_TERMINAIS = ('settled', 'resolved_no_buy', 'no_signal')
_STATUS_TERMINAIS = ('won', 'lost', 'sold')
# Mesmo schema fechado do checker (scripts/check_ensaio1_live_demo.py);
# duplicado aqui para a pre-checagem nao importar o checker inteiro.
_SCHEMA_EVIDENCIA = 'ensaio1-dry-evidence/v1'
_COMMIT_RE = re.compile(r'^[0-9a-f]{40}$')
# Equivalencia versionada de evidencia: lista FECHADA de arquivos que
# podem mudar entre o commit da evidencia e o runner (feed/launcher/
# testes; zero em binder/checker/runner de decisao/supervisor). Fonte
# unica: o launcher delega para ca.
_EQUIV_CATEGORIAS = ('tests/',)
_EQUIV_ARQUIVOS = frozenset({'engine/data/forex_public_feed.py',
                             'scripts/launcher_demo_continuo.py'})


def _arquivo_regular(path: Path, max_bytes: int) -> bytes | None:
    try:
        if is_link(path) or not path.is_file():
            return None
        with path.open('rb') as fh:
            raw = fh.read(max_bytes + 1)
    except OSError:
        return None
    return raw if len(raw) <= max_bytes else None


def ler_halt(work_root) -> dict | None:
    """Le o HALT_SISTEMA de forma limitada. Devolve motivo, sha256 do
    conteudo exato e se o motivo e migravel; None se ausente, link,
    grande demais ou ilegivel (fail-closed: ilegivel nao migra)."""
    raw = _arquivo_regular(Path(work_root) / 'HALT_SISTEMA',
                           _MAX_HALT_BYTES)
    if raw is None:
        return None
    try:
        doc = json.loads(raw)
    except ValueError:
        return None
    motivo = doc.get('motivo') if type(doc) is dict else None
    if type(motivo) is not str or _CODIGO_RE.match(motivo) is None:
        return None
    return {
        'motivo': motivo,
        'sha256': hashlib.sha256(raw).hexdigest(),
        'migravel': motivo in MOTIVOS_HALT_MIGRAVEIS,
    }


def _parada_do_dono(work: Path) -> bool:
    return any((work / nome).exists() for nome in ('STOP', 'STOP_DONO'))


def _grava_json_exclusivo(path: Path, doc: dict) -> None:
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as fh:
        fh.write(json.dumps(doc, sort_keys=True))
        fh.flush()
        os.fsync(fh.fileno())


def arquivar_halt(work_root, *, motivo_esperado: str,
                  sha256_esperado: str | None = None,
                  provas=(), agora=None) -> dict | None:
    """Move HALT migravel (+ medicao irma) para o arquivo de migracao.

    Exige motivo migravel igual ao esperado, hash igual ao esperado
    quando informado, provas em codigos fechados e nenhuma parada do
    dono. O manifesto com hashes e gravado ANTES da mudanca; qualquer
    falha deixa o HALT no lugar (a medicao volta se ja tiver saido).
    Devolve {motivo, arquivo, sha256} ou None sem tocar em nada.
    """
    work = Path(work_root)
    if motivo_esperado not in MOTIVOS_HALT_MIGRAVEIS:
        return None
    provas = tuple(provas or ())
    if not provas or any(type(p) is not str or _PROVA_RE.match(p) is None
                         for p in provas):
        return None
    if sha256_esperado is not None and (
            type(sha256_esperado) is not str
            or _SHA256_RE.match(sha256_esperado) is None):
        return None
    if _parada_do_dono(work):
        return None
    atual = ler_halt(work)
    if atual is None or atual['motivo'] != motivo_esperado:
        return None
    if sha256_esperado is not None and atual['sha256'] != sha256_esperado:
        return None
    halt = work / 'HALT_SISTEMA'
    medicao = work / 'HALT_SISTEMA.medicao.json'
    medicao_raw = _arquivo_regular(medicao, _MAX_HALT_BYTES)
    ts = int(time.time() if agora is None else agora)
    base = work / _PASTA_ARQUIVO
    try:
        base.mkdir(parents=True, exist_ok=True)
        if is_link(base):
            return None
        destino = None
        for n in range(1, 100):
            nome = 'halt-%s-%d-%s' % (motivo_esperado, ts,
                                      atual['sha256'][:8])
            if n > 1:
                nome += '-%d' % n
            candidato = base / nome
            try:
                candidato.mkdir()
            except FileExistsError:
                continue
            destino = candidato
            break
        if destino is None:
            return None
        _grava_json_exclusivo(destino / 'manifesto-migracao.json', {
            'tipo': 'halt_arquivado',
            'motivo': motivo_esperado,
            'sha256': atual['sha256'],
            'medicao_sha256': (hashlib.sha256(medicao_raw).hexdigest()
                               if medicao_raw is not None else None),
            'provas': list(provas),
            'arquivado_em': ts,
            'modo': 'DEMO',
        })
    except OSError:
        return None
    # Reconfere o conteudo exato antes de mover: HALT trocado no meio
    # do caminho (outro processo gravou um novo) nao e arquivado.
    conferido = ler_halt(work)
    if conferido is None or conferido['sha256'] != atual['sha256'] \
            or _parada_do_dono(work):
        return None
    medicao_movida = False
    try:
        if medicao_raw is not None:
            os.replace(medicao, destino / medicao.name)
            medicao_movida = True
        os.replace(halt, destino / halt.name)
    except OSError:
        if medicao_movida:
            try:
                os.replace(destino / medicao.name, medicao)
            except OSError:
                pass
        return None
    return {'motivo': motivo_esperado, 'arquivo': str(destino),
            'sha256': atual['sha256']}


def audit_estrito_limpo(db_path) -> bool:
    """Audit da revisao manual: banco existente, tabelas presentes e
    nenhum intent/ordem fora de estado terminal (unknown incluido).
    Qualquer duvida = False. Somente leitura."""
    if not db_path:
        return False
    p = Path(db_path)
    if is_link(p) or not p.is_file():
        return False
    try:
        with closing(sqlite3.connect(p.as_uri() + '?mode=ro', uri=True,
                             timeout=1.0)) as c:
            c.execute('PRAGMA query_only=ON')
            tabelas = {r[0] for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if 'order_intents' not in tabelas or 'orders' not in tabelas:
                return False
            marks = ','.join('?' * len(_ESTADOS_TERMINAIS))
            n = c.execute(
                'SELECT count(*) FROM order_intents '
                'WHERE state NOT IN (%s)' % marks,
                _ESTADOS_TERMINAIS).fetchone()[0]
            marks2 = ','.join('?' * len(_STATUS_TERMINAIS))
            n2 = c.execute(
                'SELECT count(*) FROM orders WHERE status NOT IN (%s)'
                % marks2, _STATUS_TERMINAIS).fetchone()[0]
        return n == 0 and n2 == 0
    except (sqlite3.Error, ValueError, TypeError):
        return False


def arquivar_copia_evidencia(evidence_path, work_root, *,
                             agora=None) -> dict | None:
    """Copia manifesto (+ zip nomeado nele) da evidencia legada para
    work/arquivo-migracao/evidencia-<hash12>/, sem apagar nem mover o
    original. Idempotente: mesmo manifesto = mesmo destino, sem
    recopiar. Devolve {arquivo, sha256, novo} ou None."""
    origem = Path(evidence_path)
    raw = _arquivo_regular(origem, _MAX_MANIFESTO_BYTES)
    if raw is None:
        return None
    try:
        man = json.loads(raw)
    except ValueError:
        return None
    if type(man) is not dict:
        return None
    sha = hashlib.sha256(raw).hexdigest()
    work = Path(work_root)
    base = work / _PASTA_ARQUIVO
    destino = base / ('evidencia-' + sha[:12])
    if destino.is_dir() and not is_link(destino):
        guardado = _arquivo_regular(destino / origem.name,
                                    _MAX_MANIFESTO_BYTES)
        if guardado is not None and hashlib.sha256(
                guardado).hexdigest() == sha:
            return {'arquivo': str(destino), 'sha256': sha, 'novo': False}
        return None
    zip_nome = man.get('zip_name')
    zip_origem = None
    if type(zip_nome) is str and zip_nome \
            and Path(zip_nome).name == zip_nome:
        candidato = origem.parent / zip_nome
        if candidato.is_file() and not is_link(candidato):
            zip_origem = candidato
    ts = int(time.time() if agora is None else agora)
    try:
        base.mkdir(parents=True, exist_ok=True)
        if is_link(base):
            return None
        destino.mkdir()
        _grava_json_exclusivo(destino / 'manifesto-migracao.json', {
            'tipo': 'evidencia_legada_copiada',
            'sha256': sha,
            'zip_name': zip_nome if zip_origem is not None else None,
            'arquivado_em': ts,
        })
        shutil.copy2(origem, destino / origem.name)
        if zip_origem is not None:
            shutil.copy2(zip_origem, destino / zip_origem.name)
    except OSError:
        return None
    return {'arquivo': str(destino), 'sha256': sha, 'novo': True}


def equiv_arquivos_ok(arquivos) -> bool:
    """Lista fechada da equivalencia de evidencia (ver _EQUIV_*)."""
    if type(arquivos) is not list or not arquivos:
        return False
    for a in arquivos:
        if type(a) is not str or a.startswith('/') or '..' in a:
            return False
        if a in _EQUIV_ARQUIVOS:
            continue
        if any(a.startswith(cat) for cat in _EQUIV_CATEGORIAS):
            continue
        return False
    return True


def commit_equivalente_evidencia(runner_root) -> str | None:
    """Commit E equivalente aceito para o runner R, ou None. Le
    ops/equivalencia-evidencia.json do proprio runner-root (coberto
    pelo MANIFEST do payload): E em hex40 e arquivos na lista
    fechada. Qualquer duvida = None (fail-closed)."""
    arq = Path(runner_root) / 'ops' / 'equivalencia-evidencia.json'
    raw = _arquivo_regular(arq, _MAX_MANIFESTO_BYTES)
    if raw is None:
        return None
    try:
        d = json.loads(raw)
    except ValueError:
        return None
    if type(d) is not dict:
        return None
    e = d.get('evidencia_commit')
    if type(e) is not str or _COMMIT_RE.match(e) is None:
        return None
    if not equiv_arquivos_ok(d.get('arquivos')):
        return None
    return e


def evidencia_precisa_migracao(evidence_path, commit, *,
                               commit_equivalente=None) -> list:
    """Pre-checagem barata da evidencia DRY instalada (bug 17).

    Devolve a lista de motivos fechados pelos quais a evidencia
    atual NAO serve para o commit instalado e precisa ser gerada de
    novo na propria instalacao (legado de outro commit, placeholder
    sem zip/sha, zip ausente/adulterado, simbolo nao-forex, manifesto
    ausente/ilegivel). Lista vazia = pre-checagem ok.

    Isto NAO e o gate: a prova profunda (account_ref da conta DEMO,
    reexecucao post-dry do zip) segue exclusiva do checker chamado
    pelo launcher a cada episodio. Aqui so se decide se vale a pena
    disparar a geracao automatica antes de o motor cair em HALT
    gate_evidencia sem caminho de saida. Nunca levanta, nao le
    segredo nem pin."""
    origem = Path(evidence_path)
    raw = _arquivo_regular(origem, _MAX_MANIFESTO_BYTES)
    if raw is None:
        return ['evidencia_ausente']
    try:
        man = json.loads(raw)
    except ValueError:
        return ['evidencia_ilegivel']
    if type(man) is not dict:
        return ['evidencia_ilegivel']
    motivos = []
    if man.get('schema') != _SCHEMA_EVIDENCIA:
        motivos.append('evidencia_esquema')
    sem_sinal_ok = (
        man.get('status') == 'dry_no_signal_ok'
        and man.get('checker_rc') == 2
        and man.get('trial_status') == 'no_signal_documented'
        and type(man.get('votos_gravados')) is int
        and man.get('votos_gravados') > 0)
    if not sem_sinal_ok and (
            man.get('status') != 'dry_ok' or man.get('checker_rc') != 0):
        motivos.append('dry_ok_falso')
    aceitos = {c for c in (commit, commit_equivalente)
               if type(c) is str and _COMMIT_RE.match(c)}
    if man.get('code_hash') not in aceitos:
        motivos.append('evidencia_de_outro_commit')
    if type(man.get('trial_id')) is not str or not man.get('trial_id'):
        motivos.append('evidencia_sem_trial')
    simbolo = man.get('symbol')
    if type(simbolo) is not str or not simbolo.startswith('frx'):
        motivos.append('evidencia_sem_simbolo_forex')
    zip_nome = man.get('zip_name')
    if type(zip_nome) is not str or not zip_nome \
            or Path(zip_nome).name != zip_nome:
        motivos.append('evidencia_zip_nome')
        zip_nome = None
    esperado = man.get('zip_sha256')
    if type(esperado) is not str or _SHA256_RE.match(esperado) is None:
        motivos.append('evidencia_sem_sha')
        esperado = None
    if zip_nome is not None and esperado is not None:
        zip_path = origem.parent / zip_nome
        if is_link(zip_path) or not zip_path.is_file():
            motivos.append('zip_ausente')
        else:
            h = hashlib.sha256()
            try:
                with zip_path.open('rb') as fh:
                    for bloco in iter(lambda: fh.read(1024 * 1024), b''):
                        h.update(bloco)
            except OSError:
                motivos.append('zip_ausente')
            else:
                if h.hexdigest() != esperado:
                    motivos.append('evidencia_adulterada')
    return motivos


def restaurar_evidencia_arquivada(evidence_path, work_root, commit, *,
                                  commit_equivalente=None) -> bool:
    """Bug 20: reaproveita evidencia valida ja gerada nesta maquina.

    O payload do instalador sobrescrevia evidence/ a cada install e
    a copia arquivada em work/arquivo-migracao nunca voltava: mesmo
    commit reinstalado reprocessava o ensaio DRY completo (borda +
    liquidacao, dezenas de minutos com o painel vazio). Aqui, se a
    evidencia instalada nao serve mas existe copia arquivada que
    passa na MESMA pre-checagem para o commit instalado (ou o
    equivalente versionado, motor/estrategia inalterados), ela e
    restaurada (manifesto + zip, sem apagar o arquivo) e a
    pre-checagem e refeita no destino. Qualquer duvida = False e
    nada e tocado (fail-closed: gerar de novo segue o caminho).
    O gate profundo do launcher (account_ref + reexecucao) nao muda.
    Idempotente: evidencia ja valida nao e tocada.
    """
    destino = Path(evidence_path)
    if not evidencia_precisa_migracao(
            destino, commit, commit_equivalente=commit_equivalente):
        return True
    base = Path(work_root) / _PASTA_ARQUIVO
    if is_link(base) or not base.is_dir():
        return False
    try:
        candidatos = sorted(
            (p for p in base.iterdir()
             if p.is_dir() and not is_link(p)
             and p.name.startswith('evidencia-')),
            key=lambda p: p.name, reverse=True)
    except OSError:
        return False
    for cand in candidatos:
        manifesto = cand / destino.name
        if evidencia_precisa_migracao(
                manifesto, commit,
                commit_equivalente=commit_equivalente):
            continue
        man = _le_json_dict(manifesto)
        zip_nome = man.get('zip_name') if man else None
        if type(zip_nome) is not str or not zip_nome \
                or Path(zip_nome).name != zip_nome:
            continue
        try:
            destino.parent.mkdir(parents=True, exist_ok=True)
            if is_link(destino.parent):
                return False
            shutil.copy2(cand / zip_nome, destino.parent / zip_nome)
            shutil.copy2(manifesto, destino)
        except OSError:
            return False
        return not evidencia_precisa_migracao(
            destino, commit, commit_equivalente=commit_equivalente)
    return False


def _le_json_dict(path: Path) -> dict | None:
    raw = _arquivo_regular(path, _MAX_MANIFESTO_BYTES)
    if raw is None:
        return None
    try:
        doc = json.loads(raw)
    except ValueError:
        return None
    return doc if type(doc) is dict else None


def _reconciliar_etapas_com_prova(work, estado, etapas, prefs, ts,
                                  chave_llm_no_cofre=False):
    """Parcial bug 11 (campo build 603): etapas backup/drive ficavam
    pendentes para sempre em instalacao antiga ja concluida, mesmo
    com a prova do objetivo ja existente na maquina. Reconcilia SO
    com prova real, nunca inventa:
    - deriv_demo: token DEMO validado por quem chama;
    - termos_cboe: aceite ja gravado nas preferencias;
    - google: Drive conectado (marcador ou token OAuth no cofre, a
      mesma prova de backup_status.drive_estado);
    - backup_recovery: saude 'backup_restauracao' com ultimo_ok sem
      erro posterior (o backup diario so registra esse OK depois de
      decifrar/verificar a copia). Backup apenas criado, sem
      restauracao verificada, NAO marca a etapa.
    - api_keys: somente com chave_llm_no_cofre=True, booleano de
      presenca no cofre provado por quem chama; rotulo resolvido
      sozinho nao prova chave gravada.
    Falha de leitura = etapa fica como esta."""
    def _marca(etapa, prova):
        if etapas.get(etapa, {}).get('status') != 'ok':
            estado.mark(etapa, 'ok', proof=prova, now=ts)
    _marca('deriv_demo', 'migracao_conta_demo_validada')
    if chave_llm_no_cofre is True:
        _marca('api_keys', 'chave_llm_presente_cofre')
    if prefs.get('termos_cboe') is True:
        _marca('termos_cboe', 'termos_aceitos_usuario')
    try:
        from engine.ops.backup_status import drive_estado
        if drive_estado(work) == 'conectado':
            _marca('google', 'drive_conectado_legado')
    except Exception as exc:
        from engine.data.saude_fontes import fallback
        fallback('migracao_update.drive_estado', exc)
    try:
        saude = _le_json_dict(
            work / 'saude-fontes' / 'saude_fontes.json') or {}
        rest = saude.get('backup_restauracao')
        if type(rest) is dict:
            ok_t = rest.get('ultimo_ok')
            erro_t = rest.get('ultimo_erro')
            if type(ok_t) in (int, float) \
                    and not isinstance(ok_t, bool) and ok_t > 0 \
                    and (type(erro_t) not in (int, float)
                         or erro_t <= ok_t):
                _marca('backup_recovery',
                       'backup_restauracao_verificada')
    except Exception as exc:
        from engine.data.saude_fontes import fallback
        fallback('migracao_update.backup_restauracao', exc)


def migrar_setup_legado(work_root, *, token_demo_validado: bool,
                        rotulo_ia_resolvido: bool,
                        chave_llm_no_cofre: bool = False,
                        agora=None) -> dict:
    """Marca setup de usuario antigo como concluido, com prova.

    So migra com TODOS: config-local.json existente e legivel, uso
    anterior provado (banco data/omni.db nao vazio ao lado do work,
    termos aceitos nas preferencias ou etapa ja provada no
    setup-state), token DEMO validado na corretora por quem chama e
    rotulo de chave de IA resolvido. Preserva todas as chaves da
    config (escrita atomica) e nao toca cofre, banco nem modo.
    Usuario novo (sem config ou sem uso anterior) nao e migrado: o
    assistente continua visivel. Devolve {migrado, motivo}.
    """
    work = Path(work_root)
    if token_demo_validado is not True or rotulo_ia_resolvido is not True:
        return {'migrado': False, 'motivo': 'sem_prova_demo_ou_ia'}
    config_path = work / 'config-local.json'
    prefs = _le_json_dict(config_path)
    if prefs is None:
        return {'migrado': False, 'motivo': 'sem_config_legada'}
    from engine.ops.setup_state import SetupState
    estado = SetupState(work / 'setup-state.json')
    etapas = estado.status()
    banco = work.parent / 'data' / 'omni.db'
    try:
        uso_anterior = (
            (banco.is_file() and not is_link(banco)
             and banco.stat().st_size > 0)
            or prefs.get('termos_cboe') is True
            or any(e.get('status') == 'ok' for e in etapas.values()))
    except OSError:
        uso_anterior = False
    ja_concluida = prefs.get('concluida') is True
    if not uso_anterior and not ja_concluida:
        return {'migrado': False, 'motivo': 'sem_uso_anterior_provado'}
    ts = int(time.time() if agora is None else agora)
    # Parcial bug 11: mesmo ja concluida, reconcilia as etapas cuja
    # prova ja existe (backup/drive pendentes para sempre no campo).
    _reconciliar_etapas_com_prova(
        work, estado, etapas, prefs, ts,
        chave_llm_no_cofre=chave_llm_no_cofre)
    if ja_concluida:
        return {'migrado': False, 'motivo': 'ja_concluida'}
    novas = dict(prefs)
    novas['concluida'] = True
    novas['migracao_setup'] = 'legado_v1'
    try:
        fd, tmp = tempfile.mkstemp(dir=str(work),
                                   prefix='.config-local-',
                                   suffix='.tmp')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as fh:
                json.dump(novas, fh, ensure_ascii=True, indent=1)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, config_path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError:
        return {'migrado': False, 'motivo': 'gravacao_falhou'}
    return {'migrado': True, 'motivo': 'setup_legado_migrado'}
