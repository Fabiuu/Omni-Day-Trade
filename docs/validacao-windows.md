# Validação do coletor e backup no Windows (PC do dono)

Escopo: só a pasta do projeto. Sem instalar nada além do Python 3.10+.
Tudo DEMO/grátis; nenhuma chamada à Deriv; a chave CMC só entra se o dono
apontar o arquivo do cofre.

## 1. Preparar

```bat
cd C:\caminho\para\OmniDayT
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## 2. Prova de import (sem fcntl, como no Windows)

```bat
python -c "import engine.bridge.pc_cloud_bridge, engine.ops.coletor_fontes, engine.ops.http_fetchers, engine.ops.supervisor, engine.ops.filelock, engine.ops.backup_schedule, engine.ops.backup_retention, engine.ops.demo_guard; print('imports ok')"
```

Esperado: `imports ok`. No Windows o `fcntl` não existe e nenhum desses
módulos pode quebrar no import (há teste automatizado disso no repo:
`tests/test_coletor_windows_ready.py`).

## 3. Testes automatizados

```bat
python -m pytest tests\ -q
```

Esperado: suite verde. Os testes de caminho Windows
(`_read_regular_capped` com reparse point, inode 0 recusado, key-file sem
checagem POSIX) rodam em qualquer plataforma.

## 4. Backup diário + retenção de 30 dias

```bat
set OMNI_BACKUP_PASS=uma-senha-longa-sua
python scripts\run_backup_daily.py --root . --drive-dir "C:\Users\dono\Google Drive\Omni DayT - Backups criptografados" --sources engine\data\omni.db
```

Esperado: `backup diário AAAA-MM-DD feito` e o par `backup-*.enc` +
`.manifest.json` na pasta local `backups\` e na pasta do Drive (o cliente
de desktop do Drive sobe sozinho). A poda de 30 dias roda após cada backup;
no Windows ela usa o caminho por handle (reparse point recusado, identidade
do arquivo conferida) e nunca apaga a última cópia verificada.

## 5. Coletor

```bat
python -c "open('bridge_key.bin','wb').write(__import__('os').urandom(32))"
python scripts\run_coletor.py --queue-dir . --key-file bridge_key.bin
```

Esperado: linhas `coletor: N aceitos, M enfileirados, falhas: [...]` a cada
5 min, por no máximo 2h. No Windows a checagem de permissão 0600 do
key-file não se aplica (stat não expõe ACL): manter o `bridge_key.bin` na
pasta do projeto, que fica no perfil privado do usuário.


Valida se a rede residencial acessa as APIs públicas das duas corretoras
(o sandbox de nuvem é bloqueado por país, por isso este teste só vale no
PC). Nenhuma conta, chave ou escrita: só GET público.

No prompt interativo (cmd/PowerShell):

```bat
```

(dentro de um arquivo .bat, escreva `%%{http_code}` com dois porcentos.)

Anotar e reportar APENAS a resposta observada de cada comando (o código HTTP
ou a mensagem de erro do curl), sem concluir a causa: um código de erro não
prova por si só bloqueio regional, e um timeout não prova bloqueio de rede.
O resultado observado alimenta a etapa `binance_bybit_test` do primeiro uso.

## 7. Restore de conferência (opcional)

```bat
python -c "from engine.ops.backup import verify_restore; verify_restore(r'backups\backup-<ts>.enc', '.', r'restore_teste')"
```

Esperado: arquivos restaurados em `restore_teste\` com integrity_check dos
DBs ok. Apagar a pasta depois.

## Backup one-shot

Para executar uma checagem e sair, acrescente `--once` ao comando de
`scripts/run_backup_daily.py`. Sem `--once`, o processo fica no agendador
por até 26h e avisa antes da espera de 1h. O one-shot respeita a marca
do dia e não cria outro backup se o dia já estiver coberto.
