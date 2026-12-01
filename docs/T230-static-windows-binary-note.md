# Inspeção estática Windows, T230

2026-11-08. Sem instalar, importar wheels ou executar código nativo.

Depois do inventário T228, validei os hashes internos RECORD de221arquivos nas
quatro wheels (30cffi+119cryptography+12pycparser+60websockets). Os nomes não tinham
path traversal ou duplicatas. Tags são candidatas compatíveis com CPython3.14GIL,
win_amd64 usando a biblioteca packaging já disponível para análise. Isso não
substitui teste Windows nem torna o artefato confiável só pelo hash.

Li cabeçalhos PE e tabelas de imports, sem carregar os binários:
- cffi contém _cffi_backend.cp314-win_amd64.pyd, PE AMD64, importa python314.dll,
  VCRUNTIME140.dll e APIs CRT/Windows, entre outras listadas no JSON.
- cryptography contém _rust.pyd, PE AMD64, importa python3.dll, VCRUNTIME140.dll,
  APIs CRT/Windows, CRYPT32/WS2_32/ADVAPI32 etc. Não aparece libssl/libcrypto como
  DLL direta, consistente com a documentação de ligação estática, mas a tabela
  de imports não é prova completa de todas as dependências possíveis.
- As wheels universais de websockets e pycparser não contêm .pyd/.dll.

Também baixei apenas para inspeção o ZIP oficial Python3.14.10embed-amd64. O SHA256
90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159 corresponde ao pin
do coletor atual. ZIP12619664bytes/37arquivos. Inclui python314.dll,python3.dll,
vcruntime140.dll/vcruntime140_1.dll e outras DLLs listadas no JSON. Li LICENSE.txt.

Soma comprimida runtime+wheels16907805bytes (~16,12MiB), ainda sem fontes do
aplicativo, extração, histórico, backup ou memória de execução. Não é tamanho do
instalador final. A presença de VCRUNTIME no ZIP não comprova que o alvo tem todas
as APIs do sistema ou que o aplicativo funciona ao duplo clique.

Pendentes: Windows/arquitetura real do alvo, validação de imports e extensões no
runtime embeddable, DLLs transitivas/API sets do sistema, notices nativos completos,
lock/licenças do pacote final e decisão de host. Nenhum .exe/ZIP do produto foi
montado ou instalado. O Codespace estava parado; a pesquisa não o reiniciou.

Fontes observadas:
- https://www.python.org/ftp/python/3.14.10/python-3.14.10-embed-amd64.zip
- https://www.python.org/downloads/release/python-31410/
- https://docs.python.org/3.14/using/windows.html
- https://pypi.org/pypi/cryptography/50.0.2/json
- https://pypi.org/project/cffi/
- URLs exatas das quatro wheels no inventário T228, com hashes conferidos.

Evidência técnica detalhada: T230-wheel-static-inspection.json. Não libera cloud,
REAL, instalação ou UI.
