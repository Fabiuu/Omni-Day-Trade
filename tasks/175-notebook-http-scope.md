# T175: escopo semântico do transporte NotebookAPI

NotebookFilesHTTP agora exige owner_id/notebook_id no construtor. Antes de rede,
valida body/querycontra esse notebook,JSONsemchavesextras,pathflat notebook_files,
contenttype e limite de resposta exatos. Uploadaceitasómultipartgeradopelowrapper:
uma parteJSON comnomeSHA256correto,boundaryestrito,semheaders/partesextras.
Não libera endpoint,célula,modelo ou nova fonte. Default-offdopai permanece.

Regressão ablada com apenas validação semântica removida:23falhas/3passaram.
Com validação:26novos/56focadospassam;suíte1966passou/2avisosantigos47,15s.
Essas23rejeições são testadasantesdorequestcomfakequefalhasehouverrede.
RealT174 validou transporte96bytesantesdesteendurecimento;nenhumtestecloud
adicionalaqui,portantosemnovacrencial/máquina/modelo/ordem. Sempretensãoque
allowlistbodyestabeleça autoridade do usuário ou valide semânticademercado.

ChamadoresdiretosprecisampassarIDsnomomento de criarHTTP;wrappersemalteração.
Fora detestes,nãohácallerativopersistente naárvore. ScriptpontualT174encerrado
usavaassinaturaanterior, nãoédaemon nem rotinaagendada.
