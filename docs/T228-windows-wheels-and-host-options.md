# Omni Day Trade: wheels leves e opções de host

Pesquisa pública em 2026-11-08, sem instalar ou executar pacote. Decisão de

## Resultado

Existe um conjunto de wheels para estudar um cliente CPython3.14 padrão (GIL),
Windows x64: websockets17.4, cryptography50.0.2, cffi2.1.1 e pycparser3.12.
Quatro downloads públicos somam4288141bytes (cerca4,09MiB), sem o runtime Python,
fontes do aplicativo, extração, dados ou memória de execução. SHA256 de cada
arquivo foi conferido contra o metadata PyPI. Isso não prova import/DLL/runtime
no Windows, segurança completa do pacote ou prontidão do instalador.

O alvo3.14 é proposta para manter compatibilidade com o coletor portable já
preparado, não escolha definitiva nem alegação de ser a versão Python mais nova.
Não misturar wheels cp314t (free-threaded) com o runtime padrão cp314.
O arquivo T228-windows-wheel-inventory.json registra URLs, hashes, tamanhos,
Requires-Python/Requires-Dist, licenças e estado de não-instalação/não-execução.

| Componente proposto | Artefato inspecionado | Dependências e licença observadas |
| --- | --- | --- |
| websockets17.4 | py3-none-any,212900bytes | Sem Requires-Dist; BSD-3-Clause. Mesma wheel universal/hash do coletor existente. |
| cryptography50.0.2 | cp311-abi3-win_amd64,3824692bytes | cffi>=2.0 no CPython; Apache-2.0 OR BSD-3-Clause. Wheel estável ABI3 é candidata para3.14 padrão, ainda sem prova de execução. |
| cffi2.1.1 | cp314-cp314-win_amd64,187949bytes | pycparser no CPython; MIT-0 no LICENSE da wheel, com ressalva de componentes que declarem licença própria. |
| pycparser3.12 | py3-none-any,62600bytes | Sem Requires-Dist; BSD-3-Clause. |

O metadata de cryptography lista typing-extensions apenas para Python<3.11 e
bcrypt apenas no extra ssh. Nenhum é necessário nesta proposta3.14 sem extra ssh.
Não instalar extras por conveniência. Todas as quatro wheels estavam não-yanked
no metadata consultado. As versões propostas não alteram requirements do projeto:
cryptography>=42.0 ainda não foi transformado em lockfile de produção.

## Licenças e componentes nativos

Foram lidos METADATA e os LICENSEs de dentro das quatro wheels, sem importá-las.
BSD exige manter os avisos/condições/disclaimer nas distribuições e proíbe usar
nomes dos autores como endosso sem permissão. Preservar todos os arquivos LICENSE
das wheels é a opção simples. cryptography fornece LICENSE/APACHE/BSD.

A documentação de cryptography informa wheel Windows com OpenSSL ligado
estaticamente. Isso não quer dizer que todo pacote Python transitivo desaparece:
o próprio METADATA exige cffi, que exige pycparser. Source build requer ferramentas
adicionais, portanto um futuro empacotamento deve recusar fallback sdist/compilação
em vez de instalar Rust/MSVC/OpenSSL no PC do host. O issue comunitário de cffi
1.17.1/Python3.14 ilustra esse erro de seleção, não prova nada sobre o alvo atual.

Antes do build ainda falta inventariar os avisos dos componentes nativos embutidos
(OpenSSL/Rust/crates/libffi conforme artefato final), runtime Python/terceiros e
quais DLLs realmente são necessárias no alvo. LICENSE de topo não é auditoria
jurídica completa de todo binário. O Python tem PSF e avisos de software incluído;
não resumir o pacote inteiro a uma única licença.

Python embeddable é feito para integrar um aplicativo; a documentação3.14 orienta
tratar dependências terceiras como parte do aplicativo. Não usar pip no alvo como
se fosse instalação Python comum. Hash aprovado, runtime exato, isolamento ._pth,
licenças e teste real continuam gates separados.

## Opções de arquitetura para decisão das8h

demanda; produto final sem Codespace. Comparação de engenharia, não promessa de
preço, conta, quota ou disponibilidade de fornecedor.

| Opção | Pontos a favor | Custo técnico/risco aberto |
| --- | --- | --- |
| A. PC leve + motor em outro computador próprio autorizado | Coleta/filas/backup local; tira pandas/numba e motor do PC do host; elimina Codespace do produto. | Exige outro computador identificado e disponível, transporte privado autenticado e recuperação de queda. Não sabemos se existe esse host. |
| B. Motor também local no PC do host, modelos pesados cloud on demand | Mais autonomia local, sem outro host permanente ou servidor terceirizado; menor dependência de conexão para rotinas locais. | Conflita com meta de PC leve até medir pandas/numba/motor e limites no alvo; não autorizado instalar pesado por este relatório. Precisa redesign/medições antes de aceitar. |
| C. PC leve + backend privado hospedado separado | Mantém cliente leve e separa ciclo de vida do motor; pode isolar transporte e modelos. | Exige hospedagem gratuita efetivamente comprovada, persistência/TLS/auth/quotas/uptime e manutenção. Nada disso está fechado; não substituir Codespace por uma promessa de free24/7. |

Preferência técnica provisória: avaliar A se dono tiver outro computador próprio
adequado; se não, comparar B e C com medições/custos reais. Não escolher host por
ele. Pergunta mínima: existe outro computador próprio disponível para o motor,
ou o produto deve funcionar usando somente a host + serviços cloud sob demanda?

Em todas as opções: dados e backup ficam locais quando viável; nenhuma chave em
pacote/URL/log; filas com confirmação e repetição idempotente; snapshot ausente ou
expirado fica indisponível; REAL bloqueado no backend; zero ganho/perda inventados.
Nuvem sob demanda ainda precisa upload/download privado autorizado, limite de uso,

## Fontes observadas

Metadata exato e URLs de wheels no JSON companheiro:
- https://pypi.org/pypi/cryptography/50.0.2/json
- https://pypi.org/project/cryptography/
- https://pypi.org/project/websockets/
- https://pypi.org/project/cffi/
- https://pypi.org/project/pycparser/
- https://cryptography.io/en/stable/installation/
- https://cryptography.io/en/stable/faq/
- https://docs.python.org/3.14/using/windows.html
- https://www.python.org/downloads/release/python-31410/
- https://docs.python.org/3/license.html
- https://packaging.python.org/en/latest/specifications/platform-compatibility-tags/
- https://github.com/pyca/cryptography/issues/14191 (relato comunitário, não benchmark)

Fontes principais: registros/artefatos dos mantenedores; documentação técnica;
issue comunitário como contraexemplo de instalação. Não houve consulta a contas,
instalação, build, execução de wheel, mudança de host ou novo experimento cloud.
