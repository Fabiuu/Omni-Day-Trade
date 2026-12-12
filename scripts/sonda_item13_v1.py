"""Sonda offline do item 13, v1 reconstruída a partir de 5fd9116.

Calcula decisao persistida -> inicio da escrita no transporte simulado. Os
intervalos medidos de espera programada A0/A1/B sao recortados a cada envio e
unidos antes do desconto. Nenhum dado da corretora ou do ambiente REAL.
"""

import hashlib
import platform
import socket
from dataclasses import dataclass
from pathlib import Path
from statistics import median, quantiles

VERSAO = '1.1.0'
# Dominio do hash dos identificadores (ordem do dono 04:54 12/12):
# sha256(b'omni-item13-v1\x00' + valor). Valor bruto NUNCA vai pro
# artefato; ausencia e' explicita ('indisponivel'), sem fallback
# inventado. Hashes de tipos DIFERENTES nao provam (in)dependencia -
# o tipo/fonte vem marcado em machine_id_kind.
_DOMINIO_ID = b'omni-item13-v1\x00'


def _hash_dominio(valor: str) -> str:
    return hashlib.sha256(_DOMINIO_ID + valor.encode('utf-8')).hexdigest()


def _machine_id() -> tuple:
    """(kind, sha256|None). Rota Linux: /etc/machine-id somente."""
    try:
        valor = Path('/etc/machine-id').read_text(encoding='utf-8').strip()
    except OSError:
        valor = ''
    if not valor:
        return 'indisponivel', None
    return 'etc-machine-id', _hash_dominio(valor)


def metadados_maquina() -> dict:
    """Metadados de maquina de TODO artefato de medicao (ordem 04:54):
    IDs so em sha256 com dominio; kernel/OS descritivos (nao
    identificam maquina); ausencia explicita, nunca valor inventado."""
    kind, sha = _machine_id()
    host = socket.gethostname().strip()
    return {
        'machine_id_kind': kind,
        'machine_id_sha256': sha,
        'hostname_sha256': _hash_dominio(host) if host else None,
        'os_family': platform.system().lower() or 'indisponivel',
        'kernel_release': platform.release() or 'indisponivel',
    }

EPISODIOS = 10
ENVIOS_POR_EPISODIO = 3
LIMITE_P95_RESIDUAL_MS = 300
FASES = frozenset({'A0', 'A1', 'B'})


@dataclass(frozen=True)
class Espera:
    ident: str
    fase: str
    inicio_ns: int
    fim_ns: int


def recortar_esperas(inicio_ns, fim_ns, esperas):
    """Retorna intervalos auditaveis e a duracao da uniao em nanossegundos."""
    if not 0 <= inicio_ns < fim_ns:
        raise ValueError('janela invalida')
    por_id = {}
    for espera in esperas:
        if espera.fase not in FASES or espera.inicio_ns >= espera.fim_ns:
            raise ValueError('espera invalida')
        anterior = por_id.setdefault(espera.ident, espera)
        if anterior != espera:
            raise ValueError('ID de espera conflitante')
    recortadas = sorted(
        (Espera(e.ident, e.fase, max(e.inicio_ns, inicio_ns),
                min(e.fim_ns, fim_ns)) for e in por_id.values()
         if max(e.inicio_ns, inicio_ns) < min(e.fim_ns, fim_ns)),
        key=lambda e: (e.inicio_ns, e.fim_ns, e.ident),
    )
    ponta = inicio_ns
    total_ns = 0
    for espera in recortadas:
        total_ns += max(0, espera.fim_ns - max(ponta, espera.inicio_ns))
        ponta = max(ponta, espera.fim_ns)
    return recortadas, total_ns


@dataclass(frozen=True)
class Envio:
    episodio: int
    aquecimento: bool
    simbolo: str
    decisao_ns: int
    escrita_ns: int
    esperas: tuple[Espera, ...]

    def tempos_ns(self):
        recortadas, espera = recortar_esperas(
            self.decisao_ns, self.escrita_ns, self.esperas)
        if not recortadas:
            raise ValueError('envio sem espera instrumentada')
        bruto = self.escrita_ns - self.decisao_ns
        return bruto, espera, bruto - espera


def resumir(envios):
    """Aceita somente uma serie completa, com 30 medidas e 30 warm-ups."""
    por_episodio = {}
    for envio in envios:
        if envio.episodio not in range(EPISODIOS):
            raise ValueError('episodio fora da serie')
        grupo = por_episodio.setdefault((envio.episodio, envio.aquecimento), {})
        if envio.simbolo in grupo:
            raise ValueError('envio duplicado')
        grupo[envio.simbolo] = envio.tempos_ns()
    if len(por_episodio) != EPISODIOS * 2 or any(
            len(grupo) != ENVIOS_POR_EPISODIO for grupo in por_episodio.values()):
        raise ValueError('serie incompleta')
    medidas = [medida for (_, warmup), grupo in por_episodio.items()
               if not warmup for medida in grupo.values()]
    p50_p95 = {
        nome: {'p50_ms': median(x) / 1e6,
               'p95_ms': quantiles(x, n=100, method='inclusive')[94] / 1e6}
        for nome, x in zip(('bruto', 'espera', 'residual'), zip(*medidas, strict=True),
                           strict=True)
    }
    return {'versao': VERSAO, 'amostras': len(medidas),
            'aquecimentos_excluidos': len(medidas), **p50_p95}


def main(argv=None):
    """Resume os JSON e JUnits dos 10 episodios; zero so no criterio aprovado."""
    import argparse
    import json
    from pathlib import Path
    from xml.etree import ElementTree

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('saida', type=Path)
    pasta = parser.parse_args(argv).saida
    envios = []
    for indice in range(EPISODIOS):
        base = pasta / f'episodio-{indice:02}'
        casos = list(ElementTree.parse(base.with_suffix('.xml')).iter('testcase'))
        if len(casos) != 1 or any(
                casos[0].find(tag) is not None for tag in ('failure', 'error', 'skipped')):
            raise ValueError(f'JUnit invalido ou vermelho: episodio {indice}')
        dados = json.loads(base.with_suffix('.json').read_text(encoding='utf-8'))
        if dados['versao'] != VERSAO:
            raise ValueError(f'versao diferente: episodio {indice}')
        # ordem 04:54: TODO artefato carrega metadados de maquina
        # (fail-closed: artefato sem eles nao entra no resumo)
        maquina = dados.get('maquina')
        if type(maquina) is not dict or sorted(maquina) != sorted(
                ('machine_id_kind', 'machine_id_sha256', 'hostname_sha256',
                 'os_family', 'kernel_release')):
            raise ValueError(f'artefato sem metadados de maquina: episodio {indice}')
        if maquina['machine_id_kind'] != 'indisponivel' and not (
                type(maquina['machine_id_sha256']) is str
                and len(maquina['machine_id_sha256']) == 64):
            raise ValueError(f'machine_id invalido: episodio {indice}')
        for row in dados['envios']:
            if row['episodio'] != indice:
                raise ValueError('JSON nao corresponde ao episodio')
            esperas = tuple(Espera(**e) for e in row['esperas'])
            envios.append(Envio(**{**row, 'esperas': esperas}))
    resultado = resumir(envios)
    print(json.dumps(resultado, indent=2))
    return int(resultado['residual']['p95_ms'] > LIMITE_P95_RESIDUAL_MS) * 3


if __name__ == '__main__':
    raise SystemExit(main())
