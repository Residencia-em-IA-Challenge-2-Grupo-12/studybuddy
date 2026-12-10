"""Research Agent: camada de dados do estudante, motor circadiano, acervo científico, agenda local e agente bibliotecário."""

from .acervo import (
    TEMA_PARA_BLOCO,
    EvidenciaRecuperada,
    buscar_evidencias,
    criar_material,
    inferir_carga_cognitiva,
)
from .agenda import (
    AgendaLocal,
    ErroAgenda,
    derivar_janelas_livres,
    quebrar_evento_em_janelas,
)
from .agente import (
    ESQUEMA_RESEARCH,
    PROMPT_RESEARCH,
    AgenteResearch,
    RelatoCuradoria,
    SaidaResearchLLM,
    consultas_do_contexto,
    montar_prompt_research,
)
from .circadiano import (
    EscalasCheckIn,
    calcular_indice_capacidade,
    classificar_estado_capacidade,
    derivar_picos_e_vales,
    dias_da_semana,
    expandir_janelas_refeicoes,
    expandir_janelas_sono,
    mapear_escalas_para_checkin,
)

__all__ = [
    "AgendaLocal",
    "AgenteResearch",
    "TEMA_PARA_BLOCO",
    "ESQUEMA_RESEARCH",
    "ErroAgenda",
    "EscalasCheckIn",
    "EvidenciaRecuperada",
    "PROMPT_RESEARCH",
    "RelatoCuradoria",
    "SaidaResearchLLM",
    "buscar_evidencias",
    "calcular_indice_capacidade",
    "classificar_estado_capacidade",
    "consultas_do_contexto",
    "criar_material",
    "derivar_janelas_livres",
    "derivar_picos_e_vales",
    "dias_da_semana",
    "expandir_janelas_refeicoes",
    "expandir_janelas_sono",
    "inferir_carga_cognitiva",
    "mapear_escalas_para_checkin",
    "montar_prompt_research",
    "quebrar_evento_em_janelas",
]
