"""Avaliação de alucinação compartilhada ([0.4], etapa A): checagens determinísticas, sem LLM, que rodam no CI.

- `numeros.py`: todo número, porcentagem, horário e data da resposta precisa estar no contexto recebido.
- `consistencia_grade.py`: a resposta só cita dias e horários que existem nos blocos da grade.
- `rodar.py`: aplica as duas às saídas salvas do Analysis (`experimentos/modelos/resultados/analysis/`).
"""
