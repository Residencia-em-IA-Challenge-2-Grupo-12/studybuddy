# ADR-0008 — Escrita de agenda mediante aprovação humana

**Status** Proposta de emenda ao [ADR-0007](https://residencia-em-ia-challenge-2-grupo-12.github.io/documentacao/decisoes/0007-google-calendar-somente-leitura/).

## Decisão

O Research e os demais agentes continuam acessando a agenda pelo contrato `ProvedorAgenda`, com operações de leitura e credenciais `calendar.readonly`. A Jornada pode sincronizar um plano quando o estudante autenticado aceita o termo LGPD, conecta um calendário e confirma a prévia com aprovação humana explícita e a opção de sincronização. A Jornada grava primeiro o plano confirmado no PostgreSQL. O aluno pode consultar o plano no app ou imprimi-lo em A4 mesmo quando a agenda externa estiver indisponível. Quando o provedor externo está inacessível na confirmação (com ou sem solicitação de sincronização), a confirmação usa a ocupação já observada na prévia para gravar o plano no app, não executa escrita externa e registra `nao_solicitada` ou `erro` no claim até nova prévia e confirmação bem-sucedida.

A escrita fica no pacote `agenda_escrita`. O `WriteGate` admite um escritor ativo por estudante em cada processo e aguarda operações em andamento ao encerrar o acesso. O `ApprovalClaim` persistido identifica titular, plano, seção, revisão, resumo criptográfico da agenda e ações aprovadas, incluindo cargas úteis e ETags observados. O `ClaimedCalendar` confere o claim antes de cada escrita, e a Jornada registra o resultado de cada ação. Eventos StudyBuddy usam IDs determinísticos no formato `sb<32 hexadecimais>` e propriedades privadas que identificam a ocorrência de estudo e a semana.

O cliente checa a propriedade do evento e envia `If-Match` com o ETag observado para alterar ou remover. Um HTTP 409 ou 412 indica conflito de versão. Quando a criação recebe 409, o cliente consulta o evento e trata a ação como concluída se a propriedade e o conteúdo correspondem ao que foi aprovado. Em caso de divergência, preserva a alteração externa e a versão confirmada no produto. Uma nova prévia permite observar as mudanças e colher nova aprovação.

## Identidade e armazenamento

O login Google usa OIDC com os escopos `openid email profile`, PKCE S256, nonce e estado vinculado ao navegador. O callback entrega um código de troca válido por 60 segundos. O token de sessão é emitido na troca e seu hash é guardado no banco. A primeira entrada pelo Google e o vínculo a um cadastro local com e-mail ainda sem verificação exigem novo aceite LGPD. Nesse vínculo, a Jornada invalida a senha anterior, as sessões, os estados OAuth e a credencial de escrita da conta.

A conexão com Google Calendar usa consentimento separado e incremental com `calendar.events` ou `calendar.events.owned`. As credenciais de escrita ficam em uma tabela dedicada e são cifradas por AES-256-GCM com dados associados ao titular e à finalidade. O CalendarPit 0.9.7 roda no perfil Compose `calendarpit`, com dados e credenciais fictícios, e permite testar OAuth, ETags e reconciliação em um provedor real de desenvolvimento.

A exclusão LGPD aguarda a escrita ativa e apaga em uma transação no PostgreSQL os registros da Jornada e do Research, os uploads e os trechos do estudante no pgvector. A transação também registra as revogações externas pendentes em uma fila cifrada. A API tenta revogar o acesso depois do commit e retoma a fila na próxima inicialização.

## Consequências

O plano confirmado e as operações remotas têm persistências distintas. O histórico do claim registra os passos enviados e concluídos para que uma interrupção da API possa ser investigada. Uma nova prévia e confirmação permitem reconciliar o estado remoto depois de uma interrupção. A opção de sincronização continua sujeita à autorização do provedor e aos limites da agenda escolhida.
