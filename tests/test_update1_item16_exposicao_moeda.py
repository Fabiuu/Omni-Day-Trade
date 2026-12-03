"""
item 16 (ordem registrada 03/12), TDD — o modulo engine/storage/exposicao_moeda.py NAO existe ainda; os testes DEVEM falhar ate o passo de codigo. Importacao do modulo DENTRO de uma funcao helper _mod() (import tardio) para que os pins de tabela rodem mesmo sem o modulo existente.
"""
import pytest
import sqlite3
import tempfile
from pathlib import Path


def _mod():
    """Importacao tardia da funcao verifica_exposicao_moeda (ainda nao existe)."""
    try:
        from engine.storage.exposicao_moeda import verifica_exposicao_moeda
        return verifica_exposicao_moeda
    except ImportError:
        return None


def _db_abertas(tmp_path, contratos):
    """Cria sqlite tmp com as tabelas order_intents, decisions, signals."""
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    # Criar tabelas
    cursor.execute("""
        CREATE TABLE order_intents (
            id INTEGER PRIMARY KEY,
            contract_id INTEGER,
            state TEXT,
            decision_id INTEGER,
            created_ms INTEGER
        )
    """)
    
    cursor.execute("""
        CREATE TABLE decisions (
            id INTEGER PRIMARY KEY,
            conta TEXT,
            direction TEXT,
            signal_id INTEGER
        )
    """)
    
    cursor.execute("""
        CREATE TABLE signals (
            id INTEGER PRIMARY KEY,
            symbol TEXT,
            conta TEXT,
            epoch INTEGER
        )
    """)
    
    # Inserir contratos de teste
    for contrato in contratos:
        cursor.execute("""
            INSERT INTO order_intents (contract_id, state, decision_id, created_ms)
            VALUES (?, ?, ?, ?)
        """, (contrato['contract_id'], contrato['state'], contrato.get('decision_id'), 1701388800000))
        
        if 'decision_id' in contrato:
            cursor.execute("""
                INSERT INTO decisions (id, conta, direction, signal_id)
                VALUES (?, ?, ?, ?)
            """, (contrato['decision_id'], contrato['conta'], contrato['direction'], contrato.get('signal_id')))
        
        if 'signal_id' in contrato:
            cursor.execute("""
                INSERT INTO signals (id, symbol, conta, epoch)
                VALUES (?, ?, ?, ?)
            """, (contrato['signal_id'], contrato['symbol'], contrato['conta'], 1701388800000))
    
    conn.commit()
    conn.close()
    return str(db_path)




def test_pin_universo_25_pares():
    """Teste pin: universo de 25 pares forex deve ser exato."""
    from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
    
    # Lista exata dos 25 pares conforme fonte canônica
    esperado = {
        "frxAUDCAD", "frxAUDCHF", "frxAUDJPY", "frxAUDNZD", "frxAUDUSD",
        "frxEURAUD", "frxEURCAD", "frxEURCHF", "frxEURGBP", "frxEURJPY",
        "frxEURNZD", "frxEURUSD", "frxGBPAUD", "frxGBPCAD", "frxGBPCHF",
        "frxGBPJPY", "frxGBPNZD", "frxGBPUSD", "frxNZDJPY", "frxNZDUSD",
        "frxUSDCAD", "frxUSDCHF", "frxUSDJPY", "frxUSDMXN", "frxUSDPLN"
    }
    
    assert FOREX_UNIVERSE_20261112 == esperado
    assert len(FOREX_UNIVERSE_20261112) == 25


def test_pin_10_moedas():
    """Teste pin: conjunto de 10 moedas do universo forex."""
    from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
    
    # Extrair moedas (base e cotada, sufixo apos frx, 3+3)
    moedas = set()
    for par in FOREX_UNIVERSE_20261112:
        partes = par[3:]  # remove 'frx'
        if len(partes) == 6:  # formato ABCDEF
            base = partes[:3]
            cotada = partes[3:]
            moedas.add(base)
            moedas.add(cotada)
    
    # Conjunto esperado conforme fonte canônica
    esperado = {'AUD', 'CAD', 'CHF', 'EUR', 'GBP', 'JPY', 'MXN', 'NZD', 'PLN', 'USD'}
    
    assert moedas == esperado




def test_pin_pares25_dry3():
    """Teste pin: PARES_25 de dry3_cache_m15_medida.py deve igualar FOREX_UNIVERSE_20261112."""
    # Importar PARES_25 do arquivo fonte
    import sys
    from pathlib import Path
    
    # Adicionar caminho para importar o script
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "evidencia_harness"))
    
    # Importar usando ast (mais simples que import direto)
    import ast
    
    arquivo_pares = Path(__file__).resolve().parents[1] / "scripts" / "evidencia_harness" / "dry3_cache_m15_medida.py"
    with open(arquivo_pares, 'r') as f:
        conteudo = f.read()
    
    # Extrair PARES_25 com AST
    tree = ast.parse(conteudo)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == 'PARES_25':
                    # PARES_25 é uma tupla, converter para frozenset para comparar
                    pares_25 = set()
                    if isinstance(node.value, ast.Tuple):
                        for elem in node.value.elts:
                            if isinstance(elem, ast.Constant):
                                pares_25.add(elem.value)
                    break
    
    # Importar universo canônico
    from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
    
    assert pares_25 == FOREX_UNIVERSE_20261112


if __name__ == "__main__":
    pytest.main([__file__])


def test_exposicao_moeda_1_call_bloqueia_gbpusd():
    """CALL frxEURUSD aberta DEMO: nova CALL frxGBPUSD -> BLOQUEIA (mesmo -USD)."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        
        # Ordem existente: CALL frxEURUSD (aberta)
        contrato_existente = {
            'contract_id': 1,
            'state': 'bought',
            'decision_id': 1,
            'signal_id': 1,
            'symbol': 'frxEURUSD',
            'direction': 'CALL',
            'conta': 'DEMO'
        }
        
        db_path = _db_abertas(tmp_path, [contrato_existente])
        
        # Nova ordem: CALL frxGBPUSD
        verifica = _mod()
        assert verifica is not None, "modulo ainda nao implementado"
        
        aprovado, motivo = verifica(db_path, 'DEMO', 'frxGBPUSD', 'CALL')
        
        # Deve bloquear: mesma moeda USD (-USD na exposição aberta)
        assert aprovado == False
        assert motivo == 'exposicao_moeda'


def test_exposicao_moeda_2_put_bloqueia_usdchf():
    """CALL frxEURUSD aberta DEMO: nova PUT frxUSDCHF -> BLOQUEIA (mesmo -USD)."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        
        # Ordem existente: CALL frxEURUSD (aberta)
        contrato_existente = {
            'contract_id': 1,
            'state': 'bought',
            'decision_id': 1,
            'signal_id': 1,
            'symbol': 'frxEURUSD',
            'direction': 'CALL',
            'conta': 'DEMO'
        }
        
        db_path = _db_abertas(tmp_path, [contrato_existente])
        
        # Nova ordem: PUT frxUSDCHF
        verifica = _mod()
        assert verifica is not None, "modulo ainda nao implementado"
        
        aprovado, motivo = verifica(db_path, 'DEMO', 'frxUSDCHF', 'PUT')
        
        # Deve bloquear: mesma moeda USD (-USD na exposição aberta)
        assert aprovado == False
        assert motivo == 'exposicao_moeda'


def test_exposicao_moeda_3_put_passa_opostos_eur():
    """CALL frxEURUSD aberta DEMO: nova PUT frxEURUSD -> PASSA (opostos cancelam)."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        
        # Ordem existente: CALL frxEURUSD (aberta)
        contrato_existente = {
            'contract_id': 1,
            'state': 'bought',
            'decision_id': 1,
            'signal_id': 1,
            'symbol': 'frxEURUSD',
            'direction': 'CALL',
            'conta': 'DEMO'
        }
        
        db_path = _db_abertas(tmp_path, [contrato_existente])
        
        # Nova ordem: PUT frxEURUSD (oposta, cancela a exposição)
        verifica = _mod()
        assert verifica is not None, "modulo ainda nao implementado"
        
        aprovado, motivo = verifica(db_path, 'DEMO', 'frxEURUSD', 'PUT')
        
        # Deve passar: opostos cancelam (EUR neutralizado, USD neutralizado)
        assert aprovado == True
        assert motivo is None


def test_exposicao_moeda_4_call_bloqueia_eurgbp():
    """CALL frxEURUSD aberta DEMO: nova CALL frxEURGBP -> BLOQUEIA (mesmo +EUR)."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        
        # Ordem existente: CALL frxEURUSD (aberta)
        contrato_existente = {
            'contract_id': 1,
            'state': 'bought',
            'decision_id': 1,
            'signal_id': 1,
            'symbol': 'frxEURUSD',
            'direction': 'CALL',
            'conta': 'DEMO'
        }
        
        db_path = _db_abertas(tmp_path, [contrato_existente])
        
        # Nova ordem: CALL frxEURGBP
        verifica = _mod()
        assert verifica is not None, "modulo ainda nao implementado"
        
        aprovado, motivo = verifica(db_path, 'DEMO', 'frxEURGBP', 'CALL')
        
        # Deve bloquear: mesma moeda EUR (+EUR na exposição aberta)
        assert aprovado == False
        assert motivo == 'exposicao_moeda'


def test_exposicao_moeda_5_call_passa_gbp_oposto():
    """CALL frxEURGBP aberta DEMO: nova CALL frxGBPUSD -> PASSA (GBP oposto cancela)."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        
        # Ordem existente: CALL frxEURGBP (aberta)
        contrato_existente = {
            'contract_id': 1,
            'state': 'bought',
            'decision_id': 1,
            'signal_id': 1,
            'symbol': 'frxEURGBP',
            'direction': 'CALL',
            'conta': 'DEMO'
        }
        
        db_path = _db_abertas(tmp_path, [contrato_existente])
        
        # Nova ordem: CALL frxGBPUSD
        verifica = _mod()
        assert verifica is not None, "modulo ainda nao implementado"
        
        aprovado, motivo = verifica(db_path, 'DEMO', 'frxGBPUSD', 'CALL')
        
        # Deve passar: GBP oposto cancela parcialmente
        assert aprovado == True
        assert motivo is None
