"""Testes parametrizados de validação de schemas para coletores.

Valida que:
1. Cada schema tem um payload válido que passa na validação jsonschema
2. Cada schema tem um payload inválido que falha na validação jsonschema
"""
import json
import pytest
from pathlib import Path
import jsonschema


def load_schemas():
    """Carrega todos os schemas existentes."""
    schemas_dir = Path("engine/data/schemas")
    schemas = {}
    
    for schema_file in schemas_dir.glob("*.schema.json"):
        with open(schema_file, 'r', encoding='utf-8') as f:
            schema = json.load(f)
            schema_name = schema_file.stem.replace('.schema', '')
            schemas[schema_name] = schema
    
    return schemas


def generate_valid_payload(schema):
    """Gera um payload válido com base nas propriedades do schema."""
    payload = {}
    
    if "properties" not in schema:
        return {"default": "value"}
    
    for prop_name, prop_schema in schema["properties"].items():
        if prop_name == "schema_version":
            payload[prop_name] = schema.get("schema_version", 1)
        elif "const" in prop_schema:
            # Usar o valor const
            payload[prop_name] = prop_schema["const"]
        elif "enum" in prop_schema:
            # Usar o primeiro valor do enum
            payload[prop_name] = prop_schema["enum"][0]
        elif "maxLength" in prop_schema and prop_schema.get("type") == "string":
            # Respeitar maxLength
            max_len = prop_schema["maxLength"]
            payload[prop_name] = "a" * min(max_len, 10)  # Usar string curta
        elif isinstance(prop_schema.get("type"), list):
            # Lidar com tipos como ['number', 'null']
            if "number" in prop_schema["type"]:
                payload[prop_name] = 1.0
            elif "integer" in prop_schema["type"]:
                payload[prop_name] = 1
            elif "string" in prop_schema["type"]:
                payload[prop_name] = "test"
            elif "boolean" in prop_schema["type"]:
                payload[prop_name] = True
            elif "null" in prop_schema["type"] and "number" in prop_schema["type"]:
                # Preferir número se null também estiver disponível
                payload[prop_name] = 1.0
            else:
                payload[prop_name] = None
        elif prop_schema.get("type") == "string":
            payload[prop_name] = "test"
        elif prop_schema.get("type") == "integer":
            payload[prop_name] = 1
        elif prop_schema.get("type") == "number":
            payload[prop_name] = 1.0
        elif prop_schema.get("type") == "boolean":
            payload[prop_name] = True
        elif prop_schema.get("type") == "array":
            payload[prop_name] = []
        elif prop_schema.get("type") == "object":
            payload[prop_name] = {}
        elif "anyOf" in prop_schema:
            # Tentar usar o primeiro anyOf
            first_option = prop_schema["anyOf"][0]
            if first_option.get("type") == "string":
                payload[prop_name] = "test"
            elif first_option.get("type") == "integer":
                payload[prop_name] = 1
            elif first_option.get("type") == "number":
                payload[prop_name] = 1.0
            else:
                payload[prop_name] = "default"
        else:
            payload[prop_name] = "default"
    
    # Adicionar schema_version se não estiver nas propriedades
    if "schema_version" not in payload and "schema_version" in schema:
        payload["schema_version"] = schema["schema_version"]
    
    return payload


def generate_invalid_payload(schema):
    """Gera um payload inválido violando o schema."""
    payload = generate_valid_payload(schema)
    
    # Encontrar uma propriedade required e removê-la ou alterar seu tipo
    if "required" in schema and schema["required"]:
        required_field = schema["required"][0]
        if required_field in payload:
            # Se for const, trocar por um valor diferente
            if "properties" in schema and required_field in schema["properties"]:
                prop_schema = schema["properties"][required_field]
                if "const" in prop_schema:
                    payload[required_field] = prop_schema["const"] + 1  # Trocar const
                elif "enum" in prop_schema:
                    # Criar um valor inválido para enum
                    payload[required_field] = "invalid_enum_value"
                elif isinstance(prop_schema.get("type"), list):
                    # Trocar por um tipo que não está na lista
                    if "string" in prop_schema["type"]:
                        payload[required_field] = 123  # Trocar string para número
                    elif "number" in prop_schema["type"] or "integer" in prop_schema["type"]:
                        payload[required_field] = "invalid_string"  # Trocar número para string
                    else:
                        # Remover o campo required
                        del payload[required_field]
                elif prop_schema.get("type") == "string":
                    if "maxLength" in prop_schema:
                        # Exceder maxLength
                        max_len = prop_schema["maxLength"]
                        payload[required_field] = "a" * (max_len + 1)
                    else:
                        payload[required_field] = 123  # Trocar string para número
                elif prop_schema.get("type") == "integer":
                    payload[required_field] = "invalid_string"  # Trocar número para string
                else:
                    # Remover o campo required
                    del payload[required_field]
    
    return payload


# Carregar schemas uma vez
schemas = load_schemas()


@pytest.mark.parametrize("schema_name,schema", [
    (name, schema) for name, schema in schemas.items()
])
def test_valid_payload(schema_name, schema):
    """Testa que cada schema aceita um payload válido."""
    payload = generate_valid_payload(schema)
    
    try:
        jsonschema.validate(payload, schema)
        # Se não levanta exceção, o teste passa
        assert True
    except jsonschema.ValidationError as e:
        pytest.fail(f"Schema {schema_name} falhou na validação de payload válido: {e}")


@pytest.mark.parametrize("schema_name,schema", [
    (name, schema) for name, schema in schemas.items()
])
def test_invalid_payload(schema_name, schema):
    """Testa que cada schema rejeita um payload inválido."""
    payload = generate_invalid_payload(schema)
    
    # O payload deve ser inválido
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(payload, schema)


# Testes adicionais para verificar que os schemas existem
def _arquivos_schema_rastreados():
    """Arquivos *.schema.json de engine/data/schemas que o git rastreia (fonte da verdade)."""
    import subprocess
    out = subprocess.run(["git", "ls-files", "engine/data/schemas"], capture_output=True,
                         text=True, check=True).stdout.split()
    return sorted(Path(x).name for x in out if x.endswith(".schema.json"))


def _confere_schemas(carregados, arquivos):
    """Devolve a lista de problemas (vazia = ok). Funcao pura, testada com mutantes."""
    erros = []
    nomes = [a[:-len(".schema.json")] for a in arquivos]
    if len(set(nomes)) != len(nomes):
        erros.append("nomes de arquivo duplicados")
    if set(carregados) != set(nomes):
        erros.append("carregados != rastreados: %s" % sorted(set(carregados) ^ set(nomes)))
    for nome, sch in carregados.items():
        try:
            jsonschema.Draft7Validator.check_schema(sch)
        except jsonschema.SchemaError as e:
            erros.append("%s: schema invalido: %s" % (nome, e.message))
    return erros


def test_schemas_loaded():
    """Todo schema rastreado carrega, nomes unicos, e todo schema e Draft7 valido.
    (A contagem fixa 20 era constante velha: o diretorio sempre teve 19.)"""
    arquivos = _arquivos_schema_rastreados()
    assert arquivos, "nenhum schema rastreado"
    assert _confere_schemas(schemas, arquivos) == []


def test_confere_schemas_mutantes():
    arquivos = _arquivos_schema_rastreados()
    assert _confere_schemas(schemas, arquivos + ["extra.schema.json"]) != []   # arquivo sem carregar
    assert _confere_schemas(schemas, arquivos[1:]) != []                       # schema sem arquivo rastreado
    assert _confere_schemas(schemas, arquivos + [arquivos[0]]) != []           # nome duplicado
    ruim = dict(schemas)
    ruim["x"] = {"type": 12345}
    assert _confere_schemas(ruim, arquivos + ["x.schema.json"]) != []          # schema invalido


def test_each_schema_has_required_fields():
    """Verifica que cada schema tem os campos obrigatórios."""
    required_fields = ["$schema", "title", "description", "type", "schema_version"]
    
    for schema_name, schema in schemas.items():
        for field in required_fields:
            assert field in schema, f"Schema {schema_name} falta campo obrigatório: {field}"
