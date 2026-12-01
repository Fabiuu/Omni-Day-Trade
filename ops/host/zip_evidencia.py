"""t1f (decisão registrada + Driver 03:56): ZIP de evidencia com entradas
POSIX ('/') gerado pelo Python de producao, em vez do Compress-Archive
(que grava separador '\\' no PS5.1). Uso:

    zip_evidencia.py OUT.zip PATH [PATH...]

Arquivo vira entrada pelo nome de folha; diretorio vira folha/relativo.
Fail-closed: alvo ausente, nome com separador '\\', '..', raiz, drive
letter ou duplicata aborta SEM escrever o zip final (escrita atomica
via arquivo temporario ao lado). Nunca grava segredos: so recebe os
caminhos de evidencia do controlador."""
import os
import sys
import zipfile


def _entradas(paths):
    itens = []
    for p in paths:
        if os.path.isfile(p):
            itens.append((p, os.path.basename(p)))
        elif os.path.isdir(p):
            base = os.path.basename(os.path.normpath(p))
            for raiz, _dirs, arqs in os.walk(p):
                for a in sorted(arqs):
                    full = os.path.join(raiz, a)
                    arc = base + '/' + os.path.relpath(full, p).replace(
                        os.sep, '/')
                    itens.append((full, arc))
        else:
            raise SystemExit('alvo_ausente: ' + os.path.basename(p))
    return itens


def _arcname_ok(arc):
    return (bool(arc) and not arc.startswith('/') and '\\' not in arc
            and not (len(arc) > 1 and arc[1] == ':')
            and '..' not in arc.split('/'))


def main(argv):
    if len(argv) < 3:
        return 2
    out = argv[1]
    itens = _entradas(argv[2:])
    vistos = set()
    for _full, arc in itens:
        if not _arcname_ok(arc) or arc in vistos:
            return 3
        vistos.add(arc)
    tmp = out + '.tmp'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
        for full, arc in itens:
            z.write(full, arc)
    os.replace(tmp, out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
