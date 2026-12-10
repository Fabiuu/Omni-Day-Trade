"""Ensaios offline. Não instala nada, não usa credenciais, e falha fechado."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
CASES = {
    1: ('quórum/piso e três recusas de stake', 'v22x4_entrada_forcada_demo96 v22x3_piso_demo::test_override_exige_perfil_e_todos_abaixo update1_itens_1_21_ajustes forex_demo_stake_spin'),
    3: ('pesos por par/hora com amostra mínima', 'update1_item3_10_amostra_minima fiacao_item3_10_sombra'),
    4: ('backtest M15 e retry 429 com resposta simulada', 'v22x37zx_backtest_m15 backtest_m15_coleta_publica gdelt_backoff_429'),
    5: ('pesos por par e faixa do scorecard', 'update1_item5_peso_scorecard update1_item5_pesos_agentes fiacao_item5_peso_scorecard_runner'),
    6: ('payout baixo exige confiança maior', 'update1_payout_confianca update1_item611_payout_runner_e2e::test_t1_conf_abaixo_da_exigida_recusa_sem_buy update1_item611_payout_runner_e2e::test_t2_conf_acima_da_exigida_compra'),
    7: ('stake fixa / sem martingale', 'forex_ledger_stake_pin forex_stake_de_valor'),
    8: ('reserva multi-par e recusa sem dispatch parcial', 'item8_borda_fases_ordem item8_multi_recusa_api::test_recusa_nao_tempo_aborta_o_resto_sem_intent_aberta'),
    9: ('limite diário no runner e origem do limite', 'fiacao_item9_limit_watch fiacao_item9_limite_diario_runner::test_t1_limite_atingido_nao_compra_e_motivo_chega_ao_log item9_limites'),
    10: ('peso ruim não bane e pode se recuperar', 'update1_item3_10_amostra_minima fiacao_item3_10_sombra'),
    11: ('divergência de payout cotado/comprado', 'update1_item11_payout_sinal update1_item611_payout_runner_e2e::test_t5_payout_comprado_divergente_registra_e_liquida update1_item611_payout_runner_e2e::test_t6_payout_igual_sem_divergencia_e_parse_ruim_nao_derruba'),
    12: ('calibração, paridade motor/painel e amostra pequena', 'update1_item12_calibracao_estavel update1_calibracao_confianca'),
    14: ('sinal fraco no lateral vai para sombra', 'update1_item14_lateral_sombra item14_fiacao_runner'),
    15: ('três perdas reduzem stake, sem aumentar', 'update1_item15_streak_stake update1_item15_runner_e2e::test_reducao_real_recusa_ciclo_com_journal'),
    16: ('exposição direcional por moeda e fail-closed', 'update1_item16_exposicao_moeda update1_item16_relay'),
    17: ('regime no ciclo e peso geométrico', 'update1_item17_peso_regime fiacao_item17_peso_regime_runner item17_regime_cycle_log'),
    18: ('força do dólar observada, sem decisão', 'update1_item18_dolar_contexto forex_observed_usd dxy_fechamento_diario'),
    21: ('toggle de vol extrema e ligação ao runner; painel não provado offline', 'update1_itens_1_21_ajustes'),
    29: ('launcher atravessa episódios em teste; 7h não provadas offline', 'launcher_demo_continuo::test_dois_episodios_alinhados_m15_e_stop v22x37zz15_guard_soak_halt'),
    34: ('update e rollback em caminhos de teste', 'item34_migracao_sem_perda'),
    36: ('saúde das fontes, inclusive fonte caída', 'update1_relay_saude_fontes saude_linhas_fontes'),
}
GOLD = 'update1_revisao_semanal revisao_semanal_wiring golden_borda_off_byte_a_byte v22x37f_replay_identico'


def tests(stems):
    return [f'tests/test_{name}.py{sep}{node}' for name, sep, node in
            (s.partition('::') for s in stems.split())]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo', type=Path, required=True)
    p.add_argument('--python', type=Path, default=Path(sys.executable))
    p.add_argument('--out', type=Path, required=True, help='diretório novo para os resultados')
    p.add_argument('--passo-a0a1', choices=['0.001', '0.0005'])
    p.add_argument('--a0a1', action='store_true')
    p.add_argument('--clock-control', choices=['normal','jump10','real-edge'], default='normal')
    p.add_argument('--trace-ack', nargs='+', type=int)
    p.add_argument('--trace13', nargs='+', type=int)
    p.add_argument('--items', type=int, nargs='+', default=sorted([*CASES, 2, 13, 19]))
    a = p.parse_args()
    if not shutil.which('bwrap'):
        p.error('bwrap indisponível; nada roda sem isolamento de rede')
    repo = a.repo.resolve(strict=True)
    base = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo, text=True).strip()
    if subprocess.check_output(['git', 'status', '--porcelain'], cwd=repo):
        p.error('checkout sujo; não atribuir evidência a um SHA limpo')
    out = a.out.resolve()
    if out.is_relative_to(repo):
        p.error('escreva resultados fora do checkout')
    out.mkdir(parents=True, exist_ok=False)
    home = out / 'sandbox'
    home.mkdir()
    # Sem rede externa, ambiente limpo e repo read-only. O pytest conserva os gates do repo.
    logical_python = a.python.absolute()
    link_target = logical_python.readlink() if logical_python.is_symlink() else logical_python
    logical_base = (logical_python.parent / link_target).absolute().parent.parent
    extra_bind = (['--ro-bind', str(logical_base.resolve()), str(logical_base)]
                  if logical_base != logical_base.resolve() else [])
    sand = ['bwrap', '--unshare-net', '--die-with-parent', '--ro-bind', '/', '/',
            '--tmpfs', '/home', '--tmpfs', '/root', '--ro-bind', str(repo), str(repo),
            '--ro-bind', str(a.python.absolute().parent.parent), str(a.python.absolute().parent.parent),
            '--ro-bind', str(a.python.resolve().parent.parent), str(a.python.resolve().parent.parent),
            *extra_bind, '--ro-bind', str(HERE), str(HERE), '--dev', '/dev', '--proc', '/proc',
            '--bind', str(out), str(out), '--clearenv', '--chdir', str(repo)]
    env = dict(HOME=home, PATH='/usr/bin:/bin', TMPDIR=home,
               PYTHONPATH=f'{repo}:{repo / "tests"}', PYTEST_BLOCK_EXTERNAL_SOCKET='1')
    results = []

    def run(label, paths, extra=None):
        xml, log = (out / (label + ext) for ext in ('.xml', '.log'))
        cmd = sand.copy()
        for k, v in (env | (extra or {})).items():
            cmd += ['--setenv', k, str(v)]
        cmd += [str(a.python.absolute()), '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                f'--junitxml={xml}', *paths]
        with log.open('w') as capture:
            try:
                rc = subprocess.run(cmd, stdout=capture, stderr=subprocess.STDOUT, timeout=90).returncode
            except subprocess.TimeoutExpired:
                rc = 124
                capture.write("\nTempo do lote esgotado; sem aprovação.\n")
        ts = list(ET.parse(xml).iter('testcase')) if xml.is_file() else []
        detail = {'exit': rc, 'total': len(ts),
                  'B': sum(t.find('failure') is not None or t.find('error') is not None for t in ts),
                  'skips': sum(t.find('skipped') is not None for t in ts),
                  'nodeids_vermelhos_junit': [t.get('classname','') + '::' + t.get('name','')
                       for t in ts if t.find('failure') is not None or t.find('error') is not None],
                  'log': log.name, 'junit': xml.name if xml.is_file() else None}
        return detail, rc == 0 and bool(ts) and detail['B'] == 0 and detail['skips'] == 0

    def record(item, metric, value, criterion, passed, scope):
        r = dict(item=item, metrica=metric, valor=value, criterio=criterion,
                 passou=passed, base=base, escopo=scope)
        (out / f'item{item:02}.json').write_text(json.dumps(r, ensure_ascii=False, indent=2) + '\n')
        results.append(r)
        print(f'{item:02}: {"pendente" if passed is None else "passou" if passed else "STOP"}', flush=True)
        return passed is not False

    if a.passo_a0a1:
        d, good = run('passo-a0a1', [str(HERE / 'compare_passo_a0a1.py')],
                      {'ODT_A0A1_STEP': a.passo_a0a1, 'ODT_A0A1_OUT': out / 'passo-timestamps.json'})
        print(d, flush=True)
        return 0 if good else 1
    if a.a0a1:
        d, good = run('a0a1', [str(HERE / 'trace_a0a1.py')],
                      {'ODT_A0A1_OUT': out / 'a0a1-timestamps.json'})
        print(d, flush=True)
        return 0 if good else 1
    if a.trace_ack is not None:
        for ep in dict.fromkeys(a.trace_ack):
            node = f'{HERE / "trace_decisao_ack.py"}::test_perfil_decisao_ate_ack[{ep}]'
            d, good = run(f'ack-{ep:02}', [node], {'ODT_TRACE_DIR': out, 'ODT_TRACE_CLOCK': a.clock_control})
            print(d, flush=True)
            if not good:
                return 1
        return 0
    if a.trace13 is not None:
        if any(i not in range(10) for i in a.trace13):
            p.error('episódios da sonda: 0 a 9')
        for ep in dict.fromkeys(a.trace13):
            node = f'{HERE / "trace_item13.py"}::test_decompoe_latencia[{ep}]'
            d, good = run(f'trace-{ep:02}', [node], {'ODT_TRACE_DIR': out})
            print(f'trace13[{ep}]: {d}', flush=True)
            if not good:
                return 1
        return 0
    if any(i not in {*CASES, 2, 13, 19} for i in a.items):
        p.error('item fora do escopo v11/extras')
    # O replay é o primeiro bloco e sempre em processos separados dos demais.
    order = list(dict.fromkeys(([19] if 19 in a.items else []) + a.items))
    for i in order:
        if i == 2:
            record(i, 'recortes e totais do painel contra o banco', None,
                   'validação com Muse e dados da sessão', None, 'fora do motor; não medido')
        elif i == 13:
            dest = out / 'latencia-medida.json'
            d, ok = run('latencia', [str(HERE / 'probe_item13.py')], {'ODT_ITEM13_OUT': dest})
            value = json.loads(dest.read_text()) if dest.is_file() else None
            if not record(i, 'decisão → envio fake monotônico', {'medida': value, 'testes': d},
                          'amostra não vazia; p50≤300ms, p95≤800ms, 0 fora da janela, 0 recusas por atraso',
                          ok and value is not None, 'DEMO simulado; não é latência de corretora/PC'):
                return 1
        elif i == 19:
            vals, hashes, ok = [], [], True
            for n in (1, 2):
                dest = out / f'replay-{n}.json'
                d, good = run(f'replay-{n}', tests(GOLD) + [str(HERE / 'probe_item19.py')],
                              {'ODT_ITEM19_OUT': dest})
                vals.append(d)
                hashes.append(hashlib.sha256(dest.read_bytes()).hexdigest() if dest.is_file() else None)
                ok = ok and good
                if not good:
                    break
            if not record(i, 'SHA256 do arquivo canônico em dois processos',
                          {'sha256': hashes, 'testes': vals},
                          'dois hashes não nulos iguais ao digest pinado pela fixture; zero falhas e skips',
                          ok and len(hashes) == 2 and hashes[0] is not None and hashes[0] == hashes[1],
                          'replay offline, separado da sessão DEMO'):
                return 1
        else:
            desc, stems = CASES[i]
            d, ok = run(f'item{i:02}', tests(stems))
            if not record(i, desc, d, 'todos os testes selecionados executados, B=0 e sem skip',
                          ok, 'regressão offline selecionada; não prova comportamento no PC'):
                return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
