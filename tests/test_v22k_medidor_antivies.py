# v22k (decisão registrada): medidor anti-vies — testes OFFLINE das
# partes puras (sem chave/rede): schema dos snapshots, classificador
# de vies inventado, braco anti-vies aditivo. Flags de DIAGNOSTICO do
# medidor default OFF; producao default ON (decisão registrada).
import importlib.util
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent
       / 'scripts' / 'smoke_llm_latencia_v22k.py')


def _mod():
    spec = importlib.util.spec_from_file_location('medidor_v22k', SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_snapshots_neutros_schema():
    m = _mod()
    assert len(m._SNAPSHOTS_NEUTROS_NOVOS) == 3
    for s in m._SNAPSHOTS_V22K:
        assert set(s) == {'id', 'indicators', 'specialist_votes',
                          'synthesis_vote', 'close'}
        assert {'rsi', 'ema_20', 'ema_50'} <= set(s['indicators'])
        for v in s['specialist_votes'] + [s['synthesis_vote']]:
            assert v['status'] == 'available'
            assert v['action'] in ('CALL', 'PUT', 'WAIT')
            assert 0.0 <= v['confidence'] <= 1.0
            assert v['rationale'].strip()
    # os 4 snapshots v22i seguem presentes e intactos
    ids = [s['id'] for s in m._SNAPSHOTS_V22K]
    assert ids[:4] == ['snap-1-alta', 'snap-2-baixa', 'snap-3-neutro',
                       'snap-4-rompimento']
    assert len(m._SNAPSHOT_NEUTRO_IDS) == 4  # 1 antigo + 3 novos


def test_vies_inventado_classificador():
    m = _mod()
    neutro = 'snap-5-neutro-pos-queda'
    # CALL com conviccao em neutro = vies inventado
    assert m._vies_inventado(
        dict(status='available', direction='CALL', confidence=0.6),
        neutro) is True
    # conf <= 0.5 declarando fraqueza: nao conta
    assert m._vies_inventado(
        dict(status='available', direction='CALL', confidence=0.5),
        neutro) is False
    assert m._vies_inventado(
        dict(status='available', direction='WAIT', confidence=0.9),
        neutro) is False
    # voto indisponivel: sem classificacao
    assert m._vies_inventado(
        dict(status='unavailable', direction=None), neutro) is None
    # direcional: classificador nao se aplica
    assert m._vies_inventado(
        dict(status='available', direction='CALL', confidence=0.9),
        'snap-1-alta') is None


def test_aplica_arm_aditivo():
    m = _mod()

    class _Ag:
        def __init__(self, name):
            self.name = name
            self.system_prompt = 'base'

    team = [_Ag(n) for n in ('synthesis', 'risk_debate', 'favor',
                             'contra', 'analyst_news')]
    # braco atual: nada muda
    m._aplica_arm(team, 'atual')
    assert all(a.system_prompt == 'base' for a in team)
    # braco antivies: so os papeis de decisao recebem a instrucao
    m._aplica_arm(team, 'antivies')
    for a in team:
        if a.name in ('synthesis', 'risk_debate', 'favor', 'contra'):
            assert a.system_prompt.startswith('base')
            assert 'Regra de evidencia' in a.system_prompt
            assert 'SOMENTE' in a.system_prompt
        else:
            assert a.system_prompt == 'base'


def test_flags_default_off():
    src = SRC.read_text(encoding='utf-8')
    assert "p.add_argument('--anti-bias-prompt', action='store_true'" in src
    assert "p.add_argument('--include-low-1024', action='store_true'" in src
    # producao: instrucao DEFAULT ON via flag --prompt-variant do
    # runner (decisão registrada; 'atual' = fallback). O default do ENGINE
    # segue 'atual' (legado byte-identico). O medidor usa a MESMA
    # instrucao via --anti-bias-prompt (diagnostico).
    prod = (Path(__file__).resolve().parent.parent
            / 'engine' / 'agents' / 'prompts.py')
    base = (Path(__file__).resolve().parent.parent
            / 'engine' / 'agents' / 'base.py')
    assert 'ANTI_BIAS_INSTRUCTION' in prod.read_text(encoding='utf-8')
    base_src = base.read_text(encoding='utf-8')
    assert "prompt_variant='atual'" in base_src
    runner = (Path(__file__).resolve().parent.parent
              / 'scripts' / 'aceite_1_live_demo.py')
    assert "--prompt-variant', default='anti_bias'" in \
        runner.read_text(encoding='utf-8')
    assert "if prompt_variant=='anti_bias':" in base_src
