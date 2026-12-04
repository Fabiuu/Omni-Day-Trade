"""Garante o pin de opentelemetry-api usado pela suite de testes."""
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _pin_opentelemetry_api(arquivo):
    for linha in (RAIZ / arquivo).read_text(encoding='utf-8').splitlines():
        linha = linha.split('#', 1)[0].strip()
        m = re.match(r'^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;]+)', linha)
        if m and re.sub(r'[-_.]+', '-', m.group(1)).lower() == 'opentelemetry-api':
            return m.group(2)
    return None


def test_requirements_pina_opentelemetry_api_igual_ao_constraints():
    pin = _pin_opentelemetry_api('requirements.txt')
    constraint = _pin_opentelemetry_api('constraints.txt')
    assert pin is not None, f'requirements.txt sem pin opentelemetry-api; constraints.txt={constraint!r}'
    assert pin == constraint, f'requirements.txt={pin!r}; constraints.txt={constraint!r}'


def test_requirements_pin_opentelemetry_api_nao_e_a_versao_quebrada():
    pin = _pin_opentelemetry_api('requirements.txt')
    assert pin is not None, 'requirements.txt sem pin opentelemetry-api (esperado formato X.Y.Z)'
    assert re.fullmatch(r'\d+\.\d+\.\d+', pin), f'pin opentelemetry-api tem formato invalido: {pin!r}'
    assert pin != '1.46.0', f'pin opentelemetry-api e a versao quebrada: {pin!r}'


def test_requirements_dev_herda_requirements_txt():
    linhas = (RAIZ / 'requirements-dev.txt').read_text(encoding='utf-8').splitlines()
    assert any(linha.strip() == '-r requirements.txt' for linha in linhas)
