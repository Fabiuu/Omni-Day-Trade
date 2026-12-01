"""Manual entrypoint for the portable, read-only public collector."""
import os
import sys
from pathlib import Path


def main():
    if os.name!='nt':
        print('Este pacote é para Windows64. Nenhuma conexão iniciada.')
        return 1
    root=Path(__file__).resolve().parents[1]
    os.chdir(root)
    print('OMNI - COLETOR PÚBLICO DERIV')
    print('Sem conta, senha, token, ordens, instalação ou envio de arquivos.')
    print('Uma captura manual de até1000 candles de1min. Não fica rodando.')
    print('Arquivos locais em data\\readonly_deriv: SQLite, CSV e JSON.')
    print('Guarda:500MiB e50%CPU sustentada10s, por amostragem. Não é teto rígido.')
    print('A validação real neste PC ainda precisa ser feita. Pare se houver problema.')
    print('1: R_100 | 2: R_75 | 3: R_50 | Enter: sair sem conectar')
    choice=input('Escolha o ativo: ').strip()
    symbols={'1':'R_100','2':'R_75','3':'R_50'}
    if choice not in symbols:
        print('Cancelado. Sem conexão.')
        return 0
    symbol=symbols[choice]
    confirm=input(f'Conectar uma vez ao endpoint público para {symbol}? Digite SIM: ').strip().upper()
    if confirm!='SIM':
        print('Cancelado. Sem conexão.')
        return 0
    from engine.relay.public_capture import run_public_capture,PublicCaptureError
    try:
        candles,provenance=run_public_capture(symbol=symbol)
        print(f'OK: {len(candles)} candles recebidos. Dados em {root / "data" / "readonly_deriv"}')
        print('O CSV contém apenas esta captura. O SQLite mantém o histórico local por ativo.')
        print('Confira o JSON de origem. Candle mais recente pode ainda estar aberto.')
        return 0
    except Exception as exc:
        print(f'FALHA: {exc}')
        print('Sem repetição automática. Não confunda arquivo antigo com esta tentativa.')
        return 1


if __name__=='__main__':
    raise SystemExit(main())
