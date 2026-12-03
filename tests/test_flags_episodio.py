"""Testes do framework de flags ODT_FLAG por episodio."""
import os
import tempfile

from engine.storage.flags_episodio import FlagsEpisodio, FLAG_PATTERN, FLAGS_VALIDAS, FLAGS_DEFAULT_DESLIGADA


def test_flags_default_ligada():
    """Testa flags sao LIGADAS por default quando ausente."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        flags = FlagsEpisodio(tmp_dir)
        
        # Limpa variaveis de ambiente existentes
        old_env = {}
        for key in list(os.environ.keys()):
            if key.startswith('ODT_FLAG_'):
                old_env[key] = os.environ.pop(key)
        
        try:
            resultado = flags.flags_default()
            
            # True por default, exceto a excecao FLAGS_DEFAULT_DESLIGADA
            # (aprovada 05:52:36, ordem registrada 03/12): nasce False.
            assert len(resultado) == len(FLAGS_VALIDAS)
            for flag in FLAGS_VALIDAS:
                esperado = flag not in FLAGS_DEFAULT_DESLIGADA
                assert resultado[flag] == esperado, f"Flag {flag} default {esperado}"
            
        finally:
            # Restaura variaveis de ambiente
            for key, value in old_env.items():
                os.environ[key] = value


def test_flags_env_validas():
    """Testa leitura de flags validas do ambiente."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        flags = FlagsEpisodio(tmp_dir)
        
        # Configura flags validas
        os.environ['ODT_FLAG_ENABLE_TOKEI_GATE'] = 'true'
        os.environ['ODT_FLAG_ENABLE_ATLAS_ADJUSTMENT'] = '1'
        os.environ['ODT_FLAG_ENABLE_QUORUM_CHECK'] = 'yes'
        os.environ['ODT_FLAG_ENABLE_PROFIT_FLOOR'] = 'false'
        os.environ['ODT_FLAG_ENABLE_RISK_MANAGEMENT'] = '0'
        
        try:
            resultado = flags.valida_flags_episodio('episodio_teste')
            
            # Flags verdadeiras
            assert resultado['ODT_FLAG_ENABLE_TOKEI_GATE'] == True
            assert resultado['ODT_FLAG_ENABLE_ATLAS_ADJUSTMENT'] == True
            assert resultado['ODT_FLAG_ENABLE_QUORUM_CHECK'] == True
            
            # Flags falsas
            assert resultado['ODT_FLAG_ENABLE_PROFIT_FLOOR'] == False
            assert resultado['ODT_FLAG_ENABLE_RISK_MANAGEMENT'] == False
            
        finally:
            # Limpa variaveis de ambiente
            for key in list(os.environ.keys()):
                if key.startswith('ODT_FLAG_'):
                    del os.environ[key]


def test_flags_valor_invalido_recusa():
    """Testa valor invalido recusa episodio (fail-closed)."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        flags = FlagsEpisodio(tmp_dir)
        
        # Configura flag com valor invalido
        os.environ['ODT_FLAG_ENABLE_TOKEI_GATE'] = 'talvez'
        
        try:
            # Deve levantar ValueError
            flags.valida_flags_episodio('episodio_teste')
            assert False, "Deveria ter levantado ValueError para valor invalido"
            
        except ValueError as e:
            assert 'flag_invalida' in str(e)
        finally:
            del os.environ['ODT_FLAG_ENABLE_TOKEI_GATE']


def test_flags_desconhecida_recusa():
    """Testa flag desconhecida recusa episodio (fail-closed)."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        flags = FlagsEpisodio(tmp_dir)
        
        # Configura flag desconhecida
        os.environ['ODT_FLAG_FLAG_DESCONHECIDA'] = 'true'
        
        try:
            # Deve levantar ValueError
            flags.valida_flags_episodio('episodio_teste')
            assert False, "Deveria ter levantado ValueError para flag desconhecida"
            
        except ValueError as e:
            assert 'flag_desconhecida' in str(e)
        finally:
            del os.environ['ODT_FLAG_FLAG_DESCONHECIDA']


def test_flags_padrao_sem_env():
    """Testa comportamento quando nenhuma flag esta no ambiente."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        flags = FlagsEpisodio(tmp_dir)
        
        # Garante que nenhuma flag ODT_FLAG existe
        for key in list(os.environ.keys()):
            if key.startswith('ODT_FLAG_'):
                del os.environ[key]
        
        resultado = flags.valida_flags_episodio('episodio_teste')
        
        # True quando ausente, exceto a excecao FLAGS_DEFAULT_DESLIGADA
        # (aprovada 05:52:36, ordem registrada 03/12): nasce False.
        for flag in FLAGS_VALIDAS:
            esperado = flag not in FLAGS_DEFAULT_DESLIGADA
            assert resultado.get(flag) == esperado, f"Flag {flag} ausente = {esperado}"


def test_flags_registro_por_episodio():
    """Testa registro de flags por episodio (log)."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        flags = FlagsEpisodio(tmp_dir)
        
        # Configura algumas flags
        os.environ['ODT_FLAG_ENABLE_TOKEI_GATE'] = 'true'
        os.environ['ODT_FLAG_ENABLE_PROFIT_FLOOR'] = 'false'
        
        try:
            # Valida episodio
            resultado = flags.valida_flags_episodio('episodio_123')
            
            # Verifica que flags foram registradas (o metodo chama _registra_flags_episodio)
            assert resultado['ODT_FLAG_ENABLE_TOKEI_GATE'] == True
            assert resultado['ODT_FLAG_ENABLE_PROFIT_FLOOR'] == False
            
        finally:
            # Limpa variaveis de ambiente
            for key in list(os.environ.keys()):
                if key.startswith('ODT_FLAG_'):
                    del os.environ[key]


def test_pattern_validacao():
    """Testa padrao de validacao de nomes de flags."""
    # Validos
    assert FLAG_PATTERN.match('ODT_FLAG_ENABLE_TOKEI_GATE')
    assert FLAG_PATTERN.match('ODT_FLAG_ENABLE_ATLAS_ADJUSTMENT')
    assert FLAG_PATTERN.match('ODT_FLAG_QUORUM_CHECK_123')
    assert FLAG_PATTERN.match('ODT_FLAG_A')
    
    # Invalidos
    assert not FLAG_PATTERN.match('ODT_FLAG_lowercase')
    assert not FLAG_PATTERN.match('ODT_FLAG-com-hifen')
    assert not FLAG_PATTERN.match('ODT_FLAG ESPACO')
    assert not FLAG_PATTERN.match('ODT_FLAG')
    assert not FLAG_PATTERN.match('OUTRA_FLAG_ENABLE')


def test_flags_conjunto_validas():
    """Testa conjunto de flags validas."""
    # Verifica que flags conhecidas estao no conjunto
    assert 'ODT_FLAG_ENABLE_TOKEI_GATE' in FLAGS_VALIDAS
    assert 'ODT_FLAG_ENABLE_ATLAS_ADJUSTMENT' in FLAGS_VALIDAS
    assert 'ODT_FLAG_ENABLE_QUORUM_CHECK' in FLAGS_VALIDAS
    assert 'ODT_FLAG_ENABLE_PROFIT_FLOOR' in FLAGS_VALIDAS
    assert 'ODT_FLAG_ENABLE_RISK_MANAGEMENT' in FLAGS_VALIDAS
    
    # Verifica que nao tem flags invalidas
    for flag in FLAGS_VALIDAS:
        assert flag.isupper(), f"Flag {flag} deve ser UPPER_CASE"
        assert flag.replace('_', '').isalnum(), f"Flag {flag} deve ser alfanumerico com underscores"

