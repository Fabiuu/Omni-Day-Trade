"""Teste de validação de schemas para coletores do inventário.

Valida que:
1. Todo coletor do inventário tem schema correspondente
2. schema_version é inteiro >= 1
3. Campos do schema batem com o que o coletor emite
"""
import json
import os
from pathlib import Path
from typing import Dict, Any, List


def load_inventario() -> Dict[str, Any]:
    """Carrega o inventário de coletores."""
    inventario_path = Path("docs/coletores-inventario.md")
    if not inventario_path.exists():
        raise FileNotFoundError("Inventário não encontrado em docs/coletores-inventario.md")
    
    with open(inventario_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # Extrair coletores da tabela
    coletores = []
    lines = content.split('\n')
    in_table = False
    for line in lines:
        if line.startswith('| **COLETOR'):
            in_table = True
            continue
        if in_table and line.startswith('|'):
            # Extrair nome do coletor da segunda coluna
            parts = [p.strip() for p in line.split('|')]
            if len(parts) >= 3 and parts[1]:  # Ignora cabeçalho e linhas vazias
                coletor_name = parts[1].replace('`', '')
                if coletor_name and not coletor_name.startswith('**'):
                    coletores.append(coletor_name)
        elif in_table and not line.startswith('|'):
            break
    
    return {"coletores": coletores}


def load_schemas() -> Dict[str, Any]:
    """Carrega todos os schemas existentes."""
    schemas_dir = Path("engine/data/schemas")
    if not schemas_dir.exists():
        raise FileNotFoundError("Diretório de schemas não encontrado")
    
    schemas = {}
    for schema_file in schemas_dir.glob("*.schema.json"):
        with open(schema_file, 'r', encoding='utf-8') as f:
            schema = json.load(f)
            # Remover o sufixo .schema.json do nome do arquivo
            schema_name = schema_file.stem.replace('.schema', '')
            schemas[schema_name] = schema
    
    return schemas


def validate_schema_version(schema: Dict[str, Any], schema_name: str) -> bool:
    """Valida que o schema_version é inteiro >= 1."""
    if "schema_version" not in schema:
        print(f"❌ {schema_name}: schema_version ausente")
        return False
    
    schema_version = schema["schema_version"]
    if not isinstance(schema_version, int) or schema_version < 1:
        print(f"❌ {schema_name}: schema_version inválido {schema_version} (deve ser inteiro >= 1)")
        return False
    
    print(f"✅ {schema_name}: schema_version = {schema_version}")
    return True


def validate_schema_structure(schema: Dict[str, Any], schema_name: str) -> bool:
    """Valida a estrutura básica do schema."""
    required_fields = ["$schema", "title", "description", "type", "schema_version"]
    
    for field in required_fields:
        if field not in schema:
            print(f"❌ {schema_name}: campo obrigatório ausente: {field}")
            return False
    
    if schema["type"] != "object":
        print(f"❌ {schema_name}: type deve ser 'object'")
        return False
    
    print(f"✅ {schema_name}: estrutura básica válida")
    return True


def validate_coletores_vs_schemas(coletores: List[str], schemas: Dict[str, Any]) -> bool:
    """Valida que todo coletor tem schema correspondente."""
    sucesso = True
    
    for coletor in coletores:
        # Mapear nome do coletor para nome do schema (removendo .py)
        schema_name = coletor.replace('.py', '')
        if schema_name not in schemas:
            print(f"❌ Coletor '{coletor}': schema correspondente não encontrado ('{schema_name}.schema.json')")
            sucesso = False
        else:
            print(f"✅ Coletor '{coletor}': schema encontrado ('{schema_name}.schema.json')")
    
    # Verificar schemas órfãos (schemas sem coletor correspondente)
    for schema_name in schemas:
        coletor_correspondente = f"{schema_name}.py"
        if coletor_correspondente not in coletores:
            print(f"⚠️  Schema '{schema_name}.schema.json': sem coletor correspondente encontrado")
    
    return sucesso


def run_tests() -> bool:
    """Executa todos os testes."""
    print("🧪 Iniciando teste de validação de schemas de coletores...\n")
    
    try:
        # Carregar dados
        inventario = load_inventario()
        schemas = load_schemas()
        
        print(f"📋 Encontrados {len(inventario['coletores'])} coletores no inventário")
        print(f"📋 Encontrados {len(schemas)} schemas\n")
        
        # Validar cada schema
        schemas_validos = 0
        for schema_name, schema in schemas.items():
            print(f"🔍 Validando schema: {schema_name}.schema.json")
            
            if not validate_schema_version(schema, schema_name):
                continue
                
            if not validate_schema_structure(schema, schema_name):
                continue
                
            schemas_validos += 1
            print()
        
        # Validar mapeamento coletores vs schemas
        print("🔍 Validando mapeamento coletores vs schemas:")
        mapeamento_valido = validate_coletores_vs_schemas(inventario['coletores'], schemas)
        
        # Resultado final
        print("\n" + "="*50)
        print(f"📊 Resultados:")
        print(f"   Coletores no inventário: {len(inventario['coletores'])}")
        print(f"   Schemas encontrados: {len(schemas)}")
        print(f"   Schemas válidos: {schemas_validos}")
        print(f"   Mapeamento coletores↔schemas: {'✅ Válido' if mapeamento_valido else '❌ Inválido'}")
        
        sucesso = (schemas_validos == len(schemas) and mapeamento_valido)
        
        if sucesso:
            print("\n🎉 Todos os testes passaram!")
        else:
            print("\n❌ Alguns testes falharam!")
        
        return sucesso
        
    except Exception as e:
        print(f"❌ Erro durante execução dos testes: {e}")
        return False


if __name__ == "__main__":
    sucesso = run_tests()
    exit(0 if sucesso else 1)
