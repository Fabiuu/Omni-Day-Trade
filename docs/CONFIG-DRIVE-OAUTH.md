# Conectar o Google Drive (backup) — passo a passo

O backup criptografado do Omni Day Trade vai para o seu Google Drive via
API (não usamos Drive sincronizado). Você conecta a sua conta Google UMA
vez pela **Configuração Inicial** (card "Google") ou rodando um script.
Leva uns 5 minutos.

## O que você precisa
- Uma conta Google (a que vai guardar o backup).
- O Omni Day Trade instalado no PC.

## Passo a passo

1. **Crie um projeto no Google Cloud.**
   - Abra https://console.cloud.google.com/ e entre com a sua conta.
   - No topo, clique no seletor de projeto → **Novo projeto** → nome
     `omnidaytrade-backup` → **Criar**.

2. **Ative a Drive API.**
   - No menu, vá em **APIs e serviços → Biblioteca**.
   - Procure **Google Drive API** → clique → **Ativar**.

3. **Configure a tela de permissão (OAuth).**
   - Vá em **APIs e serviços → Tela de permissão OAuth**.
   - Tipo **Externo** → **Criar**. Preencha só o nome do app
     (`Omni Day Trade`) e o seu e-mail. Pule as demais etapas
     (pode deixar o app em "teste").

4. **Crie a credencial (client_secret).**
   - Vá em **APIs e serviços → Credenciais**.
   - **Criar credenciais → ID do cliente OAuth** → tipo
     **App para computador** → nome `omnidaytrade` → **Criar**.
   - Clique em **Fazer download do JSON** (o `client_secret`).

5. **Coloque o JSON na pasta do Omni.**
   - Salve o arquivo baixado como
     `C:\omnidayt\config\drive_credentials.json`.

6. **Conecte pela Configuração Inicial.**
   - Abra a Configuração Inicial do Omni → card **Google** →
     **Conectar**. O navegador abre o consent screen do Google;
     entre e permita. Pronto: o backup passa a subir sozinho.
   - (Alternativa: rode `python -m engine.application.drive_oauth`
     na pasta do Omni.)

## Observações
- O token fica em `config\drive_token.json` (só no seu PC). Não
  compartilhe esse arquivo nem o `client_secret`.
- O escopo pedido é o mínimo (`drive.file`): o app só vê os arquivos
  que ele mesmo cria na pasta `OmniDayTrade-backups`.
- Enquanto o Drive não estiver conectado, o backup continua sendo
  gravado localmente (snapshot de hora em hora). Nada se perde.
