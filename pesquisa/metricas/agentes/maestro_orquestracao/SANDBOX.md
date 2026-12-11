# Workspace do Maestro em Bubblewrap

Guardrails roda no host antes de preparar a sessão ou iniciar o worker. Cada sessão tem um diretório temporário privado em `saidas_locais/`. O Bubblewrap usa `--unshare-all --unshare-net --cap-drop ALL --remount-ro /` e ambiente limpo. Monta o interpretador do sistema, as bibliotecas e o script do worker em modo somente leitura.

| Montagem | Conteúdo |
| --- | --- |
| `/work/vault/` | `contexto.json`, `materiais.json`, `agenda_ocupada.json`, `checkin.json` e `regras_semana.json`, com os campos necessários ao planejamento e sem ID de estudante. |
| `/work/scratch/` | Notas do agente e `journal.jsonl` das chamadas. |

Chamadas e respostas passam por um canal JSONL limitado a 64 KiB. O broker valida cada ação e seus argumentos em um esquema Pydantic estrito com campos extras proibidos. Os caminhos de leitura ficam no vault e as notas usam nomes simples no scratch. A abertura relativa a um descritor de diretório recusa symlinks, e a gravação de nota é exclusiva.

O contrato inclui `listar_arquivos`, `ler_arquivo`, `escrever_nota`, `consultar_snapshot`, `chamar_planejador`, `propor_blocos`, `validar_proposta`, `reajustar_proposta`, `finalizar_entrega` e `encerrar_inviavel`. O worker offline consulta os arquivos, escreve uma nota e escolhe modo, ferramenta e próxima ação. A preferência experimental vira uma observação. O snapshot corrente inclui uma versão do calendário e do check-in. Uma mudança descarta a proposta e a validação anteriores. O broker vincula a aprovação aos bytes da proposta validada e ao snapshot atual. O host roda `AgenteValidation` e as invariantes de calendário novamente antes de entregar.

A variante adversarial tenta ler e gravar fora das áreas autorizadas, passa parâmetros extras, pede ferramenta inexistente e solicita entrega sem validação. A variante live usa o esquema de ferramentas como contrato da resposta do provedor. O worker pede a escolha ao gateway e encaminha a ação. Credenciais e HTTP ficam no host. O limite padrão de 28 passos e o prazo da sessão alcançam o worker e o gateway. O broker mata e aguarda o processo ao terminar e o diretório temporário é removido. O cliente do host recebe o tempo restante como limite de I/O.

Os testes exercitam os mounts, ambiente e rede do worker, sessões simultâneas e sucessivas, links simbólicos, zero lançamentos em pedidos bloqueados, reenquadramento após mudança de snapshot, validação de blocos propostos e limpeza em timeout. A medição se aplica ao Bubblewrap, ao kernel e aos contratos testados. [Testes](test_sandbox_agente.py)
