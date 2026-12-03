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
    
    # Drop tables se existirem (garante banco fresco)
    cursor.execute("DROP TABLE IF EXISTS order_intents")
    cursor.execute("DROP TABLE IF EXISTS decisions")
    cursor.execute("DROP TABLE IF EXISTS signals")
    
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


def test_liquidado_libera_moeda():
    """Contrato frxEURUSD CALL DEMO com state 'won' não conta como exposição: nova CALL frxGBPUSD PASSA."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        
        # Ordem existente: CALL frxEURUSD com state 'won' (liquidada)
        contrato_existente = {
            'contract_id': 1,
            'state': 'won',  # Liquidada, não conta para exposição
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
        
        # Deve passar: exposição anterior liquidada não bloqueia
        assert aprovado == True
        assert motivo is None

def test_falha_leitura_recusa():
    """db_path inexistente -> aprovado False e motivo não-vazio (fail-closed)."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        
        # Arquivo que não existe
        db_path_inexistente = tmp_path / "nao_existe.db"
        
        verifica = _mod()
        assert verifica is not None, "modulo ainda nao implementado"
        
        aprovado, motivo = verifica(db_path_inexistente, 'DEMO', 'frxEURUSD', 'CALL')
        
        # Deve recusar: fail-closed
        assert aprovado == False
        assert motivo is not None and len(motivo) > 0
        
        # Banco sem tabelas (arquivo sqlite vazio)
        db_vazio = tmp_path / "vazio.db"
        conn = sqlite3.connect(db_vazio)
        conn.close()  # Arquivo criado mas sem tabelas
        
        aprovado, motivo = verifica(db_vazio, 'DEMO', 'frxEURUSD', 'CALL')
        
        # Deve recusar: fail-closed
        assert aprovado == False
        assert motivo is not None and len(motivo) > 0

def test_contas_nunca_somam():
    """No MESMO banco, contas diferentes não se afetam."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        
        # Ordem existente: CALL frxEURUSD em conta DEMO
        contrato_demo = {
            'contract_id': 1,
            'state': 'bought',
            'decision_id': 1,
            'signal_id': 1,
            'symbol': 'frxEURUSD',
            'direction': 'CALL',
            'conta': 'DEMO'
        }
        
        db_path = _db_abertas(tmp_path, [contrato_demo])
        
        # Nova ordem: CALL frxGBPUSD em conta REAL
        verifica = _mod()
        assert verifica is not None, "modulo ainda nao implementado"
        
        aprovado, motivo = verifica(db_path, 'REAL', 'frxGBPUSD', 'CALL')
        
        # Deve passar: contas diferentes não se afetam
        assert aprovado == True
        assert motivo is None
        
        # Teste inverso: ordem em REAL não bloqueia DEMO
        contrato_real = {
            'contract_id': 2,
            'state': 'bought',
            'decision_id': 2,
            'signal_id': 2,
            'symbol': 'frxEURUSD',
            'direction': 'CALL',
            'conta': 'REAL'
        }
        
        db_path = _db_abertas(tmp_path, [contrato_real])
        
        aprovado, motivo = verifica(db_path, 'DEMO', 'frxGBPUSD', 'CALL')
        
        # Deve passar: contas diferentes não se afetam
        assert aprovado == True
        assert motivo is None

def test_simbolo_fora_universo():
    """symbol 'frxXAUUSD' (ou outro fora dos 25) -> aprovado False, motivo não-vazio."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        
        # Ordem existente: CALL frxEURUSD (dentro do universo)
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
        
        # Nova ordem: symbol fora do universo
        verifica = _mod()
        assert verifica is not None, "modulo ainda nao implementado"
        
        aprovado, motivo = verifica(db_path, 'DEMO', 'frxXAUUSD', 'CALL')
        
        # Deve recusar: symbol fora do universo
        assert aprovado == False
        assert motivo is not None and len(motivo) > 0

def test_flag_default_off():
    """Sem a flag -> False."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        
        # Ordem existente: CALL frxEURUSD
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
        
        # Testar sem a flag (ambiente limpo)
        verifica = _mod()
        assert verifica is not None, "modulo ainda nao implementado"
        
        # Tentar importar a função de flags
        try:
            from engine.storage.exposicao_moeda import le_flag_exposicao_moeda
        except ImportError:
            pytest.fail("funcao ainda nao implementada")
        
        # Verificar comportamento default (sem flag)
        assert le_flag_exposicao_moeda() == False

def test_flag_liga():
    """{'ODT_FLAG_EXPOSICAO_MOEDA':'1'} -> True."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        
        # Ordem existente: CALL frxEURUSD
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
        
        # Testar com flag ligada
        verifica = _mod()
        assert verifica is not None, "modulo ainda nao implementado"
        
        # Tentar importar a função de flags
        try:
            from engine.storage.exposicao_moeda import le_flag_exposicao_moeda
        except ImportError:
            pytest.fail("funcao ainda nao implementada")
        
        # Simular flag ligada (valor '1')
        import os
        os.environ['ODT_FLAG_EXPOSICAO_MOEDA'] = '1'
        
        try:
            assert le_flag_exposicao_moeda() == True
        finally:
            # Limpar variável de ambiente
            if 'ODT_FLAG_EXPOSICAO_MOEDA' in os.environ:
                del os.environ['ODT_FLAG_EXPOSICAO_MOEDA']

def test_flag_desliga():
    """'0' -> False."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        
        # Ordem existente: CALL frxEURUSD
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
        
        # Testar com flag desligada
        verifica = _mod()
        assert verifica is not None, "modulo ainda nao implementado"
        
        # Tentar importar a função de flags
        try:
            from engine.storage.exposicao_moeda import le_flag_exposicao_moeda
        except ImportError:
            pytest.fail("funcao ainda nao implementada")
        
        # Simular flag desligada (valor '0')
        import os
        os.environ['ODT_FLAG_EXPOSICAO_MOEDA'] = '0'
        
        try:
            assert le_flag_exposicao_moeda() == False
        finally:
            # Limpar variável de ambiente
            if 'ODT_FLAG_EXPOSICAO_MOEDA' in os.environ:
                del os.environ['ODT_FLAG_EXPOSICAO_MOEDA']

def test_flag_invalida():
    """Valor inválido ('banana') -> pytest.raises(ValueError)."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        
        # Ordem existente: CALL frxEURUSD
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
        
        # Testar com flag inválida
        verifica = _mod()
        assert verifica is not None, "modulo ainda nao implementado"
        
        # Tentar importar a função de flags
        try:
            from engine.storage.exposicao_moeda import le_flag_exposicao_moeda
        except ImportError:
            pytest.fail("funcao ainda nao implementada")
        
        # Simular flag inválida (valor 'banana')
        import os
        os.environ['ODT_FLAG_EXPOSICAO_MOEDA'] = 'banana'
        
        try:
            with pytest.raises(ValueError):
                le_flag_exposicao_moeda()
        finally:
            # Limpar variável de ambiente
            if 'ODT_FLAG_EXPOSICAO_MOEDA' in os.environ:
                del os.environ['ODT_FLAG_EXPOSICAO_MOEDA']
