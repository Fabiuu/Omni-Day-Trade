# Auditoria offline de snapshots T94

39 testes sintéticos: falha de rename, disco cheio, preservação de bytes, Unicode, offsets, whitelist e symlinks. Não executa comandos recebidos em payload.

Bug real reproduzido: erro durante tmp.write deixava arquivo temporário, pois tmp_path só era registrado depois de write. Antes da correção, a injeção no NamedTemporaryFile deixou um .tmp e o teste falhou; agora o caminho é registrado antes de escrever e removido no erro.

Oito falhas originais incluíam fixtures incorretas: validade superior ao horizonte, troca de tzinfo em vez de conversão de instante, timezone mal construído, falso symlink externo ainda dentro da base, expectativa de relógio que o writer não recebe, None.error e horizonte válido tratado como inválido. Foram corrigidas sem afrouxar validações do produto.

Limites: escrita atômica não equivale a fsync/durabilidade contra perda de energia. Testes de validação antes do rename não provam imunidade geral a TOCTOU. Leitor aceita symlink interno válido por contrato atual, mas rejeita escape da base; listagem e limpeza ignoram todos os symlinks.
