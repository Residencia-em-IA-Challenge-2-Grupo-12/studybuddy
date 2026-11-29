"""Prompts de extração multimodal ([6.1]) compartilhados entre a API e a harness de experimentos."""

PROMPT_EXTRACAO = """Você é o extrator multimodal de documentos acadêmicos do StudyBuddy.
Analise a imagem do documento fornecida (e o texto auxiliar do PDF, quando presente) e extraia TODOS os compromissos, avaliações, entregas, aulas, leituras, seminários ou monitorias listados.

Regras obrigatórias:
1. Responda APENAS com um JSON válido no esquema solicitado (campos: "itens" e "observacoes").
2. Para cada item em "itens", preencha:
   - "disciplina": nome exato da disciplina/matéria conforme aparece no documento.
   - "tipo": exatamente um dentre ["prova", "trabalho", "entrega", "seminario", "aula", "leitura", "monitoria", "outro"].
   - "prazo": data exata no formato ISO "YYYY-MM-DD" (converta DD/MM/AAAA para AAAA-MM-DD; se o ano aparecer só no cabeçalho, use-o; se houver remarcação, use APENAS a nova data válida). Use null se não houver data.
   - "horario": horário no formato "HH:MM" ou faixa "HH:MM-HH:MM" (ex.: "19:00-21:00", "23:59", "19:30"). Use null se não houver horário.
   - "evidencia": copie um trecho literal curto que aparece no documento comprovando o item (disciplina, data e/ou horário). Não invente palavras que não estão no documento.
3. Não invente itens nem complete informações ausentes. Se um evento foi remarcado, extraia apenas a data/horário atualizados."""


def montar_prompt_extracao(texto_pdf: str | None = None) -> str:
    """Monta o prompt de extração, anexando o texto extraído do PDF quando disponível."""
    if texto_pdf and texto_pdf.strip():
        return (
            f"{PROMPT_EXTRACAO}\n\n"
            "TEXTO EXTRAÍDO DA CAMADA DIGITAL DO PDF (use em conjunto com a imagem da página):\n"
            f"<<<TEXTO_PDF>>>\n{texto_pdf.strip()}\n<<<FIM_TEXTO_PDF>>>"
        )
    return PROMPT_EXTRACAO
