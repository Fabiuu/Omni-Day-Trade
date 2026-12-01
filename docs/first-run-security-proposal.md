# Primeiro uso pessoal - proposta antes da implementação

Pedido original de07/11/2026,20:24BRT: pacote o mais pronto possível para uso
nos computadores do dono. UI congelada. Nenhuma ordem é autorizada pelo onboarding.

## O que pode vir pronto
Dependências empacotadas, configuração pública, endereços oficiais, conta esperada,
travas DEMO, diagnósticos e fluxo CLI. Sem tokens/chaves/refresh tokens dentro do
ZIP, instalador, Git, argumentos de processo, CSV ou logs. As sessões do assistente
não se transferem automaticamente ao programa instalado.

## Fluxo CLI proposto
1. Verificar ambiente e diretório próprio, sem rede interna nem pastas de terceiros.
2. Configurar cofre local Windows DPAPI CurrentUser, não LocalMachine, ACL restrita.
3. Google pelo navegador padrão, OAuth Desktop, PKCE/state e callback loopback.
4. Deriv pelo fluxo oficial, conferir identidade e DEMO. Rejeitar conta real.
5. Vincular chaves dos provedores pelo canal seguro, sem exibir. Validar uma chamada
   mínima somente quando o usuário confirmar teste e a quota estiver verificada.
6. Autodiagnóstico termina em pronto ou precisa_reautenticar. Ordens permanecem
   desligadas; instalar/autorizar não significa ativar negociação.

## Google e backup
Preferência técnica proposta: drive.file em pasta visível escolhida para backup.
Alternativa appDataFolder é oculto, só a aplicação acessa, não permite abrir backup
legado de outro app. Cliente OAuth do projeto e pasta ainda não verificados/criados.
Refresh token fica cifrado no cofre local, renovação enquanto válida, reconectar se
revogada/expirada. Backup de dados não carrega credenciais.

## Deriv: limitação documentada
Documentação workflow atual declara que não há refresh tokens: acesso expira e exige
reautorização. Introdução OAuth menciona refresh opcional. Não prometer login único
para sempre. Validar implementação real e app registrado antes de codificar. Callback
registrado, PKCE, state, escopos mínimos. Sem payments/admin, sem conta real e sem
ativação automática de ordens. Não substituir silenciosamente OAuth por PAT.

## Vários computadores e chaves
DPAPI normalmente prende ao mesmo usuário/PC: reconectar no outro PC. Proteção em
repouso não protege contra malware rodando como o próprio usuário. Não usar blob
DPAPI como backup portátil de segredos. Múltiplos provedores/chaves é desenho futuro;
hoje HttpLlmClient usa uma chave/endpoint por instância, FCC externo pode ter fallback.
Sem rodízio para contornar quotas. Registrar modelo/provedor efetivo por decisão,
limites por conta e pausas em429, credenciais inválidas e saldo não verificado.

## Fontes conferidas07/11/2026
- https://developers.google.com/identity/protocols/oauth2/native-app
- https://developers.google.com/workspace/drive/api/guides/appdata
- https://developers.google.com/workspace/drive/api/guides/api-specific-auth
- https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata
- https://developers.deriv.com/docs/workflows/
- https://developers.deriv.com/docs/intro/oauth

Proposta somente. Nenhum cliente OAuth criado, conta alterada, código CLI implementado
ou credencial de produto provisionada por esta proposta.
