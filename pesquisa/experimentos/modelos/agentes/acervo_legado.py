"""Base legada: os 20 resumos escritos à mão que eram a base do RAG antes da ingestão de PDFs ([7.1]).

Aposentada da API: a base agora é a camada ouro do Databricks (`python -m ingestao publicar`). Os resumos e o
código que os indexava ficam aqui só para reproduzir os experimentos e relatórios antigos de `pesquisa/`.
"""

from __future__ import annotations

from pathlib import Path

from langchain_core.documents import Document

from app.modules.rag.fontes import nome_fonte

DATA_DIR = Path(__file__).resolve().parents[3] / "dados" / "base_legada"

# Catálogo de metadados ricos dos 20 artigos científicos da base curada
CATALOGO_ARTIGOS: dict[str, dict[str, str]] = {
    "artigo_01_active_recall_karpicke.txt": {
        "bloco_tematico": "retencao_neurociencia",
        "carga_recomendada": "alta",
        "tecnica_principal": "Active Recall",
        "autor_ano": "Karpicke & Roediger (2008)",
    },
    "artigo_02_spaced_repetition_cepeda.txt": {
        "bloco_tematico": "retencao_neurociencia",
        "carga_recomendada": "baixa",
        "tecnica_principal": "Repetição Espaçada",
        "autor_ano": "Cepeda et al. (2006)",
    },
    "artigo_03_interleaving_rohwer.txt": {
        "bloco_tematico": "retencao_neurociencia",
        "carga_recomendada": "alta",
        "tecnica_principal": "Prática Intercalada",
        "autor_ano": "Rohrer & Taylor (2007)",
    },
    "artigo_04_cognitive_load_sweller.txt": {
        "bloco_tematico": "retencao_neurociencia",
        "carga_recomendada": "ambas",
        "tecnica_principal": "Gestão da Carga Cognitiva",
        "autor_ano": "Sweller (2005)",
    },
    "artigo_05_sleep_consolidation_walker.txt": {
        "bloco_tematico": "retencao_neurociencia",
        "carga_recomendada": "ambas",
        "tecnica_principal": "Consolidação no Sono",
        "autor_ano": "Walker (2009)",
    },
    "artigo_06_deep_work_newport.txt": {
        "bloco_tematico": "foco_produtividade",
        "carga_recomendada": "alta",
        "tecnica_principal": "Deep Work",
        "autor_ano": "Newport (2016)",
    },
    "artigo_07_attention_residue_leroy.txt": {
        "bloco_tematico": "foco_produtividade",
        "carga_recomendada": "alta",
        "tecnica_principal": "Mitigação de Resíduo de Atenção",
        "autor_ano": "Leroy (2009)",
    },
    "artigo_08_implementation_intentions_gollwitzer.txt": {
        "bloco_tematico": "foco_produtividade",
        "carga_recomendada": "ambas",
        "tecnica_principal": "Intenções de Implementação (Se-Então)",
        "autor_ano": "Gollwitzer (1999)",
    },
    "artigo_09_timeboxing_allen.txt": {
        "bloco_tematico": "foco_produtividade",
        "carga_recomendada": "ambas",
        "tecnica_principal": "Timeboxing",
        "autor_ano": "Allen & Pozen (2012)",
    },
    "artigo_10_pomodoro_cirillo.txt": {
        "bloco_tematico": "foco_produtividade",
        "carga_recomendada": "ambas",
        "tecnica_principal": "Pomodoro",
        "autor_ano": "Cirillo (2006)",
    },
    "artigo_11_temporal_motivation_steel.txt": {
        "bloco_tematico": "comportamento_procrastinacao",
        "carga_recomendada": "ambas",
        "tecnica_principal": "Decomposição de Metas (TMT)",
        "autor_ano": "Steel (2007)",
    },
    "artigo_12_perfectionism_flett.txt": {
        "bloco_tematico": "comportamento_procrastinacao",
        "carga_recomendada": "ambas",
        "tecnica_principal": "Combate ao Overplanning",
        "autor_ano": "Flett & Hewitt (2002)",
    },
    "artigo_13_habit_loop_wood.txt": {
        "bloco_tematico": "comportamento_procrastinacao",
        "carga_recomendada": "baixa",
        "tecnica_principal": "Loop do Hábito",
        "autor_ano": "Wood & Rünger (2016)",
    },
    "artigo_14_willpower_depletion_baumeister.txt": {
        "bloco_tematico": "comportamento_procrastinacao",
        "carga_recomendada": "alta",
        "tecnica_principal": "Preservação Volitiva Matinal",
        "autor_ano": "Baumeister et al. (1998)",
    },
    "artigo_15_self_efficacy_bandura.txt": {
        "bloco_tematico": "comportamento_procrastinacao",
        "carga_recomendada": "baixa",
        "tecnica_principal": "Microtarefas de Autoeficácia",
        "autor_ano": "Bandura (1977)",
    },
    "artigo_16_pareto_engineering_box.txt": {
        "bloco_tematico": "planejamento_editais",
        "carga_recomendada": "alta",
        "tecnica_principal": "Princípio de Pareto 80/20",
        "autor_ano": "Box et al. (1987)",
    },
    "artigo_17_study_cycle_perez.txt": {
        "bloco_tematico": "planejamento_editais",
        "carga_recomendada": "ambas",
        "tecnica_principal": "Ciclo de Estudos Flexível",
        "autor_ano": "Meirelles & Perez (2015)",
    },
    "artigo_18_project_based_learning_thomas.txt": {
        "bloco_tematico": "planejamento_editais",
        "carga_recomendada": "alta",
        "tecnica_principal": "Project-Based Learning (PBL)",
        "autor_ano": "Thomas (2000)",
    },
    "artigo_19_dual_burden_clt_martins.txt": {
        "bloco_tematico": "planejamento_editais",
        "carga_recomendada": "ambas",
        "tecnica_principal": "Micro-blocos CLT",
        "autor_ano": "Martins & Silveira (2020)",
    },
    "artigo_20_feynman_technique_gleick.txt": {
        "bloco_tematico": "planejamento_editais",
        "carga_recomendada": "alta",
        "tecnica_principal": "Técnica Feynman",
        "autor_ano": "Gleick & Goodstein (1992)",
    },
}


def metadados_do_artigo(source: str) -> dict[str, str]:
    """Retorna os metadados catalogados para o nome do arquivo de origem."""
    arquivo = nome_fonte(source)
    return dict(
        CATALOGO_ARTIGOS.get(
            arquivo,
            {
                "bloco_tematico": "geral",
                "carga_recomendada": "ambas",
                "tecnica_principal": "Estudo Estruturado",
                "autor_ano": "Base Curada",
            },
        )
    )


def _dividir_texto(
    texto: str,
    *,
    chunk_size: int = 500,
    chunk_overlap: int = 50,
) -> list[tuple[str, int]]:
    """Segmentação hierárquica idêntica ao RecursiveCharacterTextSplitter (separadores ['\\n\\n', '\\n', '. ', ' ', ''])."""
    texto = texto.strip()
    if len(texto) <= chunk_size:
        return [(texto, 0)] if texto else []

    # Primeiro separa cabeçalho bibliográfico (TÍTULO/AUTORES/TEMA) do corpo do artigo quando houver '\n\n'
    if "\n\n" in texto:
        cabecalho, corpo = texto.split("\n\n", 1)
        if len(cabecalho) <= chunk_size:
            offset_corpo = texto.find(corpo)
            fatias_corpo = _dividir_bloco_continuo(corpo, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
            return [(cabecalho.strip(), 0)] + [(trecho, offset_corpo + ini) for trecho, ini in fatias_corpo]

    return _dividir_bloco_continuo(texto, chunk_size=chunk_size, chunk_overlap=chunk_overlap)


def _dividir_bloco_continuo(
    bloco: str,
    *,
    chunk_size: int = 500,
    chunk_overlap: int = 50,
) -> list[tuple[str, int]]:
    if len(bloco) <= chunk_size:
        return [(bloco.strip(), 0)] if bloco.strip() else []

    resultado: list[tuple[str, int]] = []
    pos = 0
    n = len(bloco)
    while pos < n:
        fim = min(n, pos + chunk_size)
        if fim < n:
            janela = bloco[pos:fim]
            corte = max(janela.rfind(". "), janela.rfind("\n"), janela.rfind(" "))
            if corte > chunk_size // 3:
                fim = pos + corte + (1 if bloco[pos + corte] == "." else 0)
        trecho = bloco[pos:fim].strip()
        if trecho:
            resultado.append((trecho, pos))
        if fim >= n:
            break
        pos = max(pos + 1, fim - chunk_overlap)
    return resultado


def carregar_e_segmentar_acervo(
    data_dir: Path | None = None,
    *,
    chunk_size: int = 500,
    chunk_overlap: int = 50,
) -> list[Document]:
    """Carrega os 20 resumos de `pesquisa/dados/base_legada/` e gera os chunks com metadados ricos."""
    diretorio = data_dir or DATA_DIR
    if not diretorio.exists():
        raise FileNotFoundError(f"Diretório de artigos científicos não encontrado: {diretorio}")

    arquivos = sorted(diretorio.glob("*.txt"))
    if not arquivos:
        raise FileNotFoundError(f"Nenhum arquivo .txt encontrado em {diretorio}")

    chunks: list[Document] = []
    chunk_id = 0
    for caminho in arquivos:
        conteudo = caminho.read_text(encoding="utf-8")
        meta_artigo = metadados_do_artigo(caminho.name)
        fatias = _dividir_texto(conteudo, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        for texto_fatia, start_index in fatias:
            eh_cabecalho = texto_fatia.startswith("TÍTULO:") and len(texto_fatia) <= 235
            chunks.append(
                Document(
                    page_content=texto_fatia,
                    metadata={
                        "source": f"dados/base_legada/{caminho.name}",
                        "arquivo": caminho.name,
                        "chunk_id": chunk_id,
                        "start_index": start_index,
                        "tipo_chunk": "cabecalho" if eh_cabecalho else "conteudo",
                        **meta_artigo,
                    },
                )
            )
            chunk_id += 1
    return chunks
