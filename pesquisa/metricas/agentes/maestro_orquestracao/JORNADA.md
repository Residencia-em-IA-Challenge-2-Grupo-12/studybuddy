# Sonda offline da jornada

`executar_jornada()` retorna um dicionário serializável em JSON, com uma entrada para cada controlador offline. Cada execução cria um banco SQLite em memória independente, cadastra um estudante, persiste um material, cria e recalcula a prévia, confirma a segunda e recarrega o plano. A sonda verifica que a prévia contém os blocos reais produzidos pelo motor, associados ao material e às janelas, respeita a duração e o teto enviados, preserva a validação e transmite as rotas `planejar` e `reajustar`. A exceção semanal compõe a ocupação do contexto. Uma prévia inexistente é rejeitada. Os testes também verificam a resposta do serviço a um motor sem proposta, a repetibilidade e a ausência de conexões de rede.

O adaptador recebe o contexto e as restrições reais do serviço. M0 usa `Maestro.planejar_contexto`; os demais percorrem suas respectivas estruturas de controle, com as portas da bancada inicializadas a partir daquele contexto. As portas de análise e validação são reais; comunicação, research e roteadores são os da bancada offline. O resultado registra o número de passos e as decisões dos roteadores, incluindo a rejeição da sugestão adversarial.

A sonda não exercita HTTP, Postgres, Google Agenda, modelos externos, uploads, concorrência nem o percurso de interface. A confirmação sem sincronização testa persistência SQLite, não publicação em calendário. O contexto é gerado pelo serviço a partir de dados pequenos e não representa toda a diversidade de estudantes. O recálculo aciona uma nova execução com a rota `reajustar`; não garante que o loop interno de reparo de violações tenha sido acionado. Os passos internos de uma árvore e de uma FSM usam unidades diferentes.

Para executar, com as dependências da API instaladas:

```bash
PYTHONPATH=pesquisa python -m pytest -q pesquisa/metricas/agentes/maestro_orquestracao/test_jornada.py
```

Nesta fase a entrada preparada é equivalente para os cinco controladores. O adaptador fornece diretamente o contexto, as restrições e a rota recebidos do serviço. Uma asserção verifica zero chamadas a Guardrails e Research nessa entrada. Os testes do pedido textual continuam exercitando as duas portas na ordem normal.
