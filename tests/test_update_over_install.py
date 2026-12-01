"""Teste de update-over-install: nova instalação PRESERVA SQLite/config/memórias.

Item 10 da #64: a instalação nova PRESERVA SQLite/config/memórias do PC quando 
instalada POR CIMA de uma instalação existente, provado por teste automatizado.

Cobre também a verificação funcional do item 9 (diretório com espaços no nome).
"""
import json
import os
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / 'installer'))

import update_inplace as ui


def test_update_over_install_preserva_arquivos_existentes(tmp_path):
    """Teste principal: update preserva SQLite, config e memórias existentes."""
    # 1. Cria instalação fake existente COM ESPAÇOS no nome (item 9)
    install_dir = tmp_path / "Omni Day Trade Test"
    install_dir.mkdir()
    
    # 2. Cria estrutura de diretórios existentes
    (install_dir / "app").mkdir()
    (install_dir / "painel").mkdir()
    (install_dir / "work").mkdir()
    (install_dir / "data").mkdir()
    (install_dir / "VERSION").write_text("1.0.0", encoding='utf-8')
    (install_dir / "COMMIT").write_text('b' * 40, encoding='utf-8')
    work_root = install_dir / "work"
    
    # 3. Cria SQLite com linha marcadora (item 10)
    db_path = install_dir / "data" / "robo.db"
    import sqlite3
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("CREATE TABLE IF NOT EXISTS test_table (id INTEGER, name TEXT)")
    cursor.execute("INSERT INTO test_table VALUES (1, 'EXISTENTE_ANTES_UPDATE')")
    conn.commit()
    conn.close()
    
    # 4. Cria arquivo de config existente
    config_content = '{"version": "1.0.0", "user_setting": "EXISTENTE"}'
    (install_dir / "config.json").write_text(config_content, encoding='utf-8')
    
    # 5. Cria estrutura de memórias (work_root/agents-memory/DEMO)
    agents_memory = work_root / "agents-memory" / "DEMO"
    agents_memory.mkdir(parents=True)
    
    # Cria arquivos de memória marcadores
    memory_files = {
        "agent_weights.json": '{"agent1": {"weight": 0.5, "hits": 10}}',
        "feature_stats.json": '{"feature1": {"hits": 5, "misses": 2}}',
        "learning_state.json": '{"epoch": 100, "loss": 0.01}'
    }
    
    for filename, content in memory_files.items():
        (agents_memory / filename).write_text(content, encoding='utf-8')
    
    # 6. Cria payload de update (versão nova)
    staging_dir = tmp_path / "staging"
    staging_dir.mkdir()
    
    # Cria estrutura do payload novo
    new_app = staging_dir / "app"
    new_app.mkdir()
    (new_app / "VERSION").write_text("2.0.0", encoding='utf-8')
    import hashlib as _hl
    COMMIT_FAKE = 'a' * 40
    partes = []
    for arq in sorted(new_app.rglob('*')):
        if arq.is_file() and arq.name != 'MANIFEST.sha256':
            rel = arq.relative_to(new_app).as_posix()
            partes.append('%s  ./%s' % (_hl.sha256(arq.read_bytes()).hexdigest(), rel))
    (new_app / 'MANIFEST.sha256').write_text(
        'commit: ' + COMMIT_FAKE + chr(10) + chr(10).join(partes) + chr(10), encoding='utf-8')

    # Cria novos arquivos de versão
    (staging_dir / "VERSION").write_text("2.0.0", encoding='utf-8')
    (staging_dir / "COMMIT").write_text(COMMIT_FAKE, encoding='utf-8')
    (staging_dir / "llm-labels.json").write_text('{"llm_service": "test", "llm_username": "user"}', 
                                                 encoding='utf-8')
    
    # Cria evidence directory
    evidence_dir = staging_dir / "evidence"
    evidence_dir.mkdir()
    (evidence_dir / "dry-evidence.json").write_text('{"test": "evidence"}', encoding='utf-8')
    
    # 7. Mock das funções de callback (sem rede, DEMO only)
    parado = False
    iniciado = False
    smoke_ok = False
    
    def mock_parar(install_dir):
        nonlocal parado
        parado = True
        # Simula parada limpa
        return True
    
    def mock_iniciar(install_dir):
        nonlocal iniciado
        iniciado = True
        # Simula inicialização bem sucedida
        return True
    
    def mock_smoke(install_dir):
        nonlocal smoke_ok
        smoke_ok = True
        # Simula smoke test ok
        return True
    
    def mock_log(msg):
        print(f"LOG: {msg}")
    
    # 8. Aplica update usando a lógica real do update_inplace
    resultado = ui.aplica_update(
        install_dir=str(install_dir),
        staging=str(staging_dir),
        parar=mock_parar,
        iniciar=mock_iniciar,
        smoke=mock_smoke,
        log=mock_log,
        agora=time.time()
    )
    
    # 9. Verifica resultado do update
    assert resultado['status'] == 'atualizado'
    assert resultado['commit_novo'] == COMMIT_FAKE
    assert 'backup' in resultado
    
    # 10. Verifica que arquivos EXISTENTES foram PRESERVADOS (item 10)
    
    # SQLite deve ter a linha marcadora original
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM test_table WHERE name = 'EXISTENTE_ANTES_UPDATE'")
    row = cursor.fetchone()
    conn.close()
    assert row is not None, "SQLite: linha marcadora original deve existir"
    
    # Config deve ter conteúdo original
    preserved_config = (install_dir / "config.json").read_text(encoding='utf-8')
    assert preserved_config == config_content, "Config: arquivo original deve ser preservado"
    
    # Memórias devem estar intactas
    for filename, expected_content in memory_files.items():
        memory_file = agents_memory / filename
        assert memory_file.exists(), f"Memória: {filename} deve existir"
        actual_content = memory_file.read_text(encoding='utf-8')
        assert actual_content == expected_content, f"Memória: {filename} conteúdo preservado"
    
    # 11. Verifica que arquivos da NOVA versão estão presentes
    assert (install_dir / "VERSION").read_text(encoding='utf-8').strip() == "2.0.0"
    assert (install_dir / "COMMIT").read_text(encoding='utf-8').strip() == COMMIT_FAKE
    assert (install_dir / "llm-labels.json").exists()
    
    # 12. Verifica backup foi criado
    backup_dir = Path(resultado['backup'])
    assert backup_dir.exists(), "Backup deve ter sido criado"
    assert (backup_dir / "VERSION").exists(), "Backup deve conter VERSION antigo"
    
    # 13. Verifica que diretórios preservados não foram tocados pelo staging
    assert not (staging_dir / "work").exists(), "Staging não deve conter work/"
    assert not (staging_dir / "data").exists(), "Staging não deve conter data/"


def test_update_rejeita_staging_com_work_ou_data():
    """Update deve rejeitar staging que contenha work/ ou data/."""
    tmp_path = Path(tempfile.mkdtemp())
    
    try:
        install_dir = tmp_path / "install"
        install_dir.mkdir()
        
        staging_dir = tmp_path / "staging"
        staging_dir.mkdir()
        
        # staging inválido: contém work/
        (staging_dir / "work").mkdir()
        (staging_dir / "VERSION").write_text("1.0.0", encoding='utf-8')
        
        with pytest.raises(ui.UpdateError, match='staging_nao_pode_levar_work'):
            ui.aplica_update(
                install_dir=str(install_dir),
                staging=str(staging_dir),
                parar=lambda x: None,
                iniciar=lambda x: None,
                smoke=lambda x: True,
                log=print
            )
        
        # staging inválido: contém data/
        staging_dir = tmp_path / "staging2"
        staging_dir.mkdir()
        (staging_dir / "data").mkdir()
        (staging_dir / "VERSION").write_text("1.0.0", encoding='utf-8')
        
        with pytest.raises(ui.UpdateError, match='staging_nao_pode_levar_data'):
            ui.aplica_update(
                install_dir=str(install_dir),
                staging=str(staging_dir),
                parar=lambda x: None,
                iniciar=lambda x: None,
                smoke=lambda x: True,
                log=print
            )
            
    finally:
        shutil.rmtree(tmp_path, ignore_errors=True)


def test_zip_extraction_preserve_existing_files(tmp_path):
    """Teste extra: verificação de que zip extraction não apaga arquivos existentes."""
    # Cria instalação existente
    install_dir = tmp_path / "install"
    install_dir.mkdir()
    (install_dir / "work").mkdir()
    (install_dir / "data").mkdir()
    
    # Cria arquivos existentes
    (install_dir / "work" / "existing.txt").write_text("EXISTENTE", encoding='utf-8')
    (install_dir / "data" / "robo.db").write_text("EXISTENTEDB", encoding='utf-8')
    
    # Cria zip com apenas arquivos de código (não deve conter work/data)
    zip_path = tmp_path / "test.zip"
    with zipfile.ZipFile(zip_path, 'w') as z:
        z.writestr("app/VERSION", "2.0.0")
        z.writestr("app/new_file.py", "print('new')")
        z.writestr("COMMIT", "abc123")
    
    # Extrai zip (simula update)
    ui.extrai_zip_seguro(zip_path, install_dir)
    
    # Arquivos existentes devem permanecer
    assert (install_dir / "work" / "existing.txt").exists()
    assert (install_dir / "data" / "robo.db").exists()
    
    # Novos arquivos devem estar presentes
    assert (install_dir / "app" / "VERSION").exists()
    assert (install_dir / "app" / "new_file.py").exists()
    assert (install_dir / "COMMIT").exists()

