# Contrato HTTP da jornada

A issue [#92](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/issues/92) define a fronteira HTTP da jornada. O OpenAPI em `/openapi.json` é a referência para os DTOs. As rotas `/api/v1/*` substituem a superfície provisória `/fluxo/*`. O perfil, o acervo, os check-ins e os planos têm recursos próprios. O Maestro recebe ações em `POST /api/v1/mentor/turnos`, onde pedidos de entrada, respostas, propostas e recusas têm tipos distintos. O upload passa de `/multimodal/extrair` para `/api/v1/materiais/extracoes`, com confirmação explícita após a revisão.

A implementação de referência roda em memória, sem rede. Cada recurso privado é resolvido pela sessão do estudante. O login devolve `SessaoOut` com `token` opaco, `tipo: "Bearer"` e `estudante_id`. Envie `Authorization: Bearer <token>` nas rotas protegidas. Senhas são armazenadas como hashes com sal e a exportação contém apenas os dados da jornada. O logout invalida a sessão atual. O apagamento remove toda a conta e invalida todas as sessões associadas. Reiniciar o processo limpa os dados do serviço em memória.

## Rotas

Os caminhos da tabela são relativos a `/api/v1`. Datas usam `AAAA-MM-DD`. Horários do perfil e dos compromissos usam hora local. O fuso padrão é `America/Sao_Paulo`.

| Método e caminho | Sucesso | Contrato |
| --- | --- | --- |
| `POST /auth/cadastro` | 201 | `CadastroIn` com nome, e-mail, senha e consentimento LGPD aceito e versionado. Retorna `CadastroOut`. |
| `POST /auth/login` | 200 | E-mail e senha. Retorna `SessaoOut`. |
| `DELETE /auth/sessao` | 204 | Encerra a sessão atual. |
| `GET /eu` | 200 | `PerfilProntidaoOut` com perfil, cronotipo, sono, refeições, consentimento, agenda e pendências. Cada pendência indica escopo `conta`, `semana` ou `dia` e destino `rota` ou `cartao`. |
| `PUT /eu/perfil` | 200 | Atualiza cronotipo, sono, refeições e fuso. Retorna `PerfilProntidaoOut`. |
| `PUT /eu/consentimentos/llm` | 200 | Recebe `consentido` e `versao_termo`. Retorna o consentimento registrado e seu horário. |
| `GET /eu/exportacao` | 200 | `ExportacaoDadosOut` reúne os dados da conta, consentimentos, acervo, check-ins, prévias, versões confirmadas e turnos. |
| `DELETE /eu` | 204 | Apaga os dados da conta em memória e invalida suas sessões. |
| `GET /eu/compromissos` | 200 | Lê a lista de intervalos e a declaração `sem_compromissos_fixos`. |
| `PUT /eu/compromissos` | 200 | Substitui os intervalos ou declara que a lista está vazia por escolha do estudante. |
| `GET /materiais` | 200 | Lista os materiais do estudante. |
| `POST /materiais` | 201 | Cadastra um material. O cliente pode informar um identificador. |
| `PUT /materiais/{material_id}` | 200 | Atualiza os campos do material. O identificador vem do caminho. |
| `DELETE /materiais/{material_id}` | 204 | Remove o material e as referências de página correspondentes. |
| `POST /materiais/extracoes` | 200 | Formulário multipart com `arquivo` e `pedido` opcional. Retorna `ExtracaoOut` com candidatos, evidências e avisos. |
| `POST /materiais/confirmar` | 200 | Recebe o identificador da extração, os candidatos revisados e `aprovado: true`. Só esse passo inclui candidatos no acervo. O servidor preserva as evidências originais. |
| `GET /checkins?de=&ate=` | 200 | Lista check-ins diários e de sessão no intervalo inclusivo. |
| `PUT /checkins/diarios/{data}` | 200 | Registra ou atualiza o check-in da data. Retorna as escalas, sinais e `chamadas_llm: 0`. |
| `PUT /checkins/sessoes/{bloco_ocorrencia_id}` | 200 | Registra ou atualiza o check-in de um bloco confirmado. Retorna `planejado_min` e `chamadas_llm: 0`. |
| `POST /mentor/turnos` | 200 | Recebe `client_turn_id`, ação e contexto opcional. Retorna a união discriminada por `tipo`. |
| `GET /fontes/{fonte_id}` | 200 | Detalha `artigo_NN`, `card_*` ou página de material do estudante. Os cartões registram trecho, limites, orientações de uso e fronteira não médica. |
| `POST /planos/previas` | 200 | Gera `PreviaPlanoOut` para `semana_inicio` com meta, exceções, duração, plano-base e check-in opcionais. |
| `POST /planos/{previa_id}/recalcular` | 200 | Usa os dados atuais e devolve uma nova prévia com os valores a aprovar. |
| `POST /planos/{previa_id}/confirmar` | 200 | Confirma a prévia mediante aprovação explícita e retorna a versão persistida e a reivindicação de escrita. |
| `GET /planos?semana=` | 200 | Lê o plano confirmado mais recente da semana para visualização no app e impressão A4. |
| `GET /calendario?de=&ate=` | 200 | Lê fuso, compromissos, prazos e blocos confirmados no intervalo inclusivo. |

Na extração local, páginas textuais com os rótulos `Disciplina:` e `Título:` podem gerar candidatos com citações literais. Imagens e PDFs sem texto reconhecível retornam aviso e lista vazia. Carga, duração e dificuldade estimadas ficam disponíveis para edição durante a revisão.

## Check-ins Tier 0

O diário preserva `humor`, `estresse`, `qualidade_sono` e `fadiga` em escalas inteiras de 1 a 5. Quando o estudante pula o check-in, as escalas podem ser omitidas e os sinais ficam inativos. Quando `energia` vem ausente, a jornada deriva `6 - fadiga`. `horas_sono` é uma medida separada, opcional, de 0 a 24. A jornada preserva a ausência de horas e usa uma referência interna de capacidade quando precisa montar a prévia com dados incompletos. O `CheckIn` interno continua com energia, horas de sono e estresse.

Na sessão, o status é `concluido`, `parcial` ou `pulado`. `minutos_reais` pode ser zero, um inteiro positivo ou ausente. Concentração e qualidade da sessão são opcionais, de 1 a 5. `planejado_min` é o tempo de foco da ocorrência confirmada, determinado pelo servidor. Os dois check-ins aceitam nota opcional, executam com zero chamadas LLM, dispensam o guardrail clínico e deixam a agenda intacta.

## Turnos e fontes

As ações são `mensagem`, `responder_entrada`, `pedir_tatica` e `recalcular`. Os tiers 1 e 2 exigem consentimento prévio. Com consentimento, o serviço local continua executando Tier 0, como informa `rastro`. Uma recusa de guardrail volta com HTTP 200, `tipo: "recusa"` e `veredito`. `resposta`, `precisa_entrada` e `proposta` carregam a mensagem, as pendências ou a prévia, respectivamente. Referências retornadas pelo turno podem ser abertas por `fonte_id`.

## Prévia, aprovação e agenda

O início da semana delimita sete dias. A duração solicitada pode ser 15, 30, 45, 60, 75, 90, 105 ou 120 minutos e inclui foco e pausa. Os blocos carregam `bloco_ocorrencia_id` derivado do estudante, material e intervalo, além do alinhamento e do motivo da escolha. A proposta informa o déficit de foco por material e a validação informa violações e avisos.

Para confirmar, envie `client_request_id`, `revisao_entrada`, `digest_agenda` e `aprovacao_humana_explicita: true`. A seção padrão é `semana_atual`. A revisão e o digest vinculam a aprovação à leitura usada na prévia. Divergência produz 409 `CONFLITO_VERSAO_AGENDA`. Repetir o mesmo pedido com a mesma chave retorna a mesma versão e reivindicação com `idempotente: true`. Reaproveitar a chave com outro pedido produz 409.

A API persiste o plano no app antes de tentar escrever na agenda. `sincronizar_agenda` vem desativado por padrão. A reivindicação expõe `claim_id`, provedor, status, ações aprovadas e `etag_verificado`. Cada ação tem `event_id` estável e `etag_observado`, que pode ser nulo antes da criação. Os estados são `nao_solicitada`, `sincronizado`, `conflito_versao` e `erro`. Um resultado de escrita com falha preserva o plano confirmado no app.

**Divergência em relação ao [ADR-0007](https://residencia-em-ia-challenge-2-grupo-12.github.io/documentacao/decisoes/0007-google-calendar-somente-leitura/).** O contrato da jornada prevê gravação externa no WriteGate após aprovação humana explícita, com CalendarPit em desenvolvimento e testes e Google Calendar com OAuth de leitura e escrita quando o estudante conectar a conta e aprovar a sincronização. A jornada também mantém a versão no app para consulta e impressão A4. Esta entrega simula a escrita em memória e cobre o contrato de aprovação e ETags. As conexões e a autorização externa ficam para a integração dos provedores. Tokens OAuth de calendário ficam fora dos DTOs.

## Erros

Erros HTTP e de validação da jornada usam `ErroAPI`. A resposta identifica a ocorrência em `request_id`. Os campos opcionais `campo` e `detalhes` aparecem quando há dados estruturados disponíveis.

```json
{
  "erro": {
    "codigo": "CONSENTIMENTO_LLM_OBRIGATORIO",
    "mensagem": "Autorize o uso de LLM antes de solicitar esse nível.",
    "request_id": "52cbd87189854d51bf435a0273928d0d"
  }
}
```

| Status | Motivo |
| --- | --- |
| 401 | Sessão ausente, inválida ou credenciais incorretas. |
| 403 | Falta de consentimento para Tier 1 ou 2, ou pedido de acompanhamento recusado na extração. |
| 404 | Rota ou recurso inexistente para o estudante autenticado. |
| 405 | Método indisponível na rota. |
| 409 | Conflito de versão, cadastro duplicado ou chave de idempotência vinculada a outro pedido. |
| 422 | DTO inválido, intervalo incorreto, seleção de candidatos inválida ou plano reprovado. |

Os endpoints existentes `/health`, `/examples` e `/assistente/*` mantêm sua superfície HTTP. A verificação de cópias usa `node scripts/sincronizar-mocks.mjs --check` em `web/`. A partir de `api/`, rode `.venv/bin/python ../web/scripts/validar-mocks.py` para validar as fixtures internas e HTTP e `.venv/bin/python ../web/scripts/gerar-contrato-jornada.py --check` para conferir os tipos TypeScript com o OpenAPI.
