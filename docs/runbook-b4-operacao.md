# Runbook B4 — Operação: supervisor, backup, alertas (PREPARADO, nada enviado)

Estado: módulos prontos e testados offline em `engine/ops/`. NENHUM envio,
destino externo ou agendamento real foi feito. Destino do backup aguarda
confirmação do dono (sugestão pendente: pasta privada do Drive dele).

## Supervisor (engine/ops/supervisor.py)
- Máquina de estados pura de supervisão — NÃO é deploy em produção.
- `Supervisor(work).tick(now)`: um ciclo por chamada; o loop real (systemd,
  cron ou loop do operador) decide quando chamar.
- Erro vira estado: backoff 10s, 20s, 40s... teto 600s; após 5 falhas
  consecutivas LATCHA e exige intervenção humana (sem auto-reset).
- `last_error` guarda só o TIPO da exceção (mensagem pode vazar dado).
- Não inicia com Windows, não instala nada, não abre rede por conta própria.

## Backup criptografado AEAD (engine/ops/backup.py)
- `create_backup(arquivos, project_root, out_dir, now)`: allowlist explícita
  de arquivos dentro do root do projeto (sem symlinks, sem .env/chaves/
  cookies); SQLite nunca copiado vivo — API de backup online (WAL-safe).
  tar.gz cifrado com AES-256-GCM (AEAD, dependência `cryptography`); chave por
  scrypt de OMNI_BACKUP_PASS com sal por backup. O manifesto completo vai
  DENTRO do blob (autenticado pela tag GCM); o arquivo externo
  backup-<ts>.manifest.json leva só metadados + sha256 do cifrado e nunca é
  sobrescrito (um por backup). Sem arquivo temporário de plaintext.
- `verify_restore(enc, project_root, dest)`: tag GCM autentica tudo; confere
  sha256; extrai em destino vazio (overwrite recusado) com limites anti
  tar-bomb; roda PRAGMA integrity_check em cada .db restaurado; falha limpa o
  destino parcial. Rode depois de CADA backup — backup sem restore verificado
  não é backup.
- Envio ao destino externo (quando dono confirmar): passo separado e
  manual, atualizando `sent`/`destination` no manifesto.

## Health alert com cooldown (engine/ops/health_alert.py)
- `HealthAlerter().prepare(kind, state, now)` SÓ PREPARA o alerta
  (`sent: false`); o transporte fica com a AlertQueue do dev (engine/alerts.py)
  e o envio real depende de liberação.
- Allowlist de tipos: engine_down, bridge_stale, backup_failed,
  disk_pressure, supervisor_latched, restore_failed.
- Cooldown de 30 min por tipo; mudança de estado alerta uma vez na hora.
- Texto leva só tipo, estado e timestamp — nunca segredo nem dado bruto.

## Sequência operacional sugerida (quando autorizado)
1. `create_backup` diário → `verify_restore` → só então marcar ok.
2. `Supervisor` embrulhando o ciclo do motor; latch = alerta
   `supervisor_latched` + parada para intervenção.
3. Heartbeat da ponte (B3) alimenta `bridge_stale`.

### Review boundary
All of B4 is prepared, not a deployed service. No encrypted project backup was
made or uploaded here; tests use isolated fixtures and test-only passwords.
Filename/type allowlists cannot prove file CONTENT is free of credentials or
private third-party information. Operator must inspect the exact selected files
and user-approved destination before disclosure. Never back up vault exports,
credential/config files or broad project directories automatically.

The backup currently buffers bounded archives in RAM; its maximum limits are
safety ceilings, NOT a claim the Codespace can afford a 512MB backup alongside
models. Choose much smaller explicit file sets and measure before scheduling.
Run state/cooldown are in-memory and do not prove restart-surviving supervision
or notification delivery. No alert transport/recipient grant is implied.
Windows actual filesystem/runtime behavior, private network/TLS, remote host,
quota, external destination and scheduled restore drill remain unverified.
