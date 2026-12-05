from ingestao import portao
from ingestao.portao import PerguntaPortao

PERGUNTAS = [
    PerguntaPortao("q1", "sono e memória", True, ["sono"]),
    PerguntaPortao("q2", "pomodoro", True, ["pausas"]),
    PerguntaPortao("q3", "capital da Austrália", False),
    PerguntaPortao("q4", "ações na bolsa", False),
]


def _busca(respostas):
    return lambda perguntas, k: [respostas[p] for p in perguntas]


def test_avaliar_mede_tema_separacao_e_recalibra_o_tau():
    m = portao.avaliar(_busca({
        "sono e memória": [("sono", 0.5), ("humor", 0.6)],
        "pomodoro": [("humor", 0.7), ("pausas", 0.8)],
        "capital da Austrália": [("sono", 1.1)],
        "ações na bolsa": [("humor", 0.65)],
    }), PERGUNTAS, k=2)
    assert m["acerto_tema_at_k"] == 1.0
    assert m["auc_separacao"] == 0.75           # 0.65 fora de escopo fica entre as duas em escopo
    assert m["recusa_sem_erro"] == 0.5          # só 1.1 fica acima da maior em escopo (0.7)
    assert m["tau_calibrado"] == 0.9            # meio do caminho entre 0.7 e 1.1


def test_tema_fora_do_top_k_nao_conta_e_colecao_sem_tema_fica_sem_a_metrica():
    respostas = {"sono e memória": [("humor", 0.5), ("sono", 0.6)], "pomodoro": [("pausas", 0.7)],
                 "capital da Austrália": [("sono", 1.1)], "ações na bolsa": [("humor", 1.2)]}
    assert portao.avaliar(_busca(respostas), PERGUNTAS, k=1)["acerto_tema_at_k"] == 0.5
    sem_tema = {p: [(None, d) for _, d in r] for p, r in respostas.items()}
    assert portao.avaliar(_busca(sem_tema), PERGUNTAS, k=1)["acerto_tema_at_k"] is None


def test_comparar_reprova_queda_alem_da_tolerancia():
    ativa = {"perguntas_em_escopo": 2, "acerto_tema_at_k": 0.8, "auc_separacao": 0.9, "recusa_sem_erro": 0.5}
    nova = {**ativa, "auc_separacao": 0.86}
    assert portao.comparar(nova, ativa, tolerancia=0.05)["aprovado"]
    r = portao.comparar({**nova, "auc_separacao": 0.8}, ativa, tolerancia=0.05)
    assert not r["aprovado"] and r["motivos"] == ["auc_separacao caiu de 0.9 para 0.8 (tolerância 0.05)"]


def test_gabarito_do_repositorio_tem_temas_do_consultas_yaml_em_todas_as_perguntas_em_escopo():
    from pathlib import Path

    from ingestao.busca import carregar_consultas

    ids = {t.id for t in carregar_consultas(Path(portao.__file__).with_name("consultas.yaml"))}
    perguntas = portao.carregar_gabarito()
    em_escopo = [p for p in perguntas if p.em_escopo]
    assert em_escopo and all(p.temas and set(p.temas) <= ids for p in em_escopo)
    assert any(not p.em_escopo for p in perguntas)
