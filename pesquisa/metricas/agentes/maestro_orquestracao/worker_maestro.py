"""Políticas do agente isolado. A autoridade sobre as ferramentas fica no broker."""
import json
import os
import resource
import sys

MAX = 65536


def limitar_recursos():
    for recurso, limite in ((resource.RLIMIT_CORE, 0), (resource.RLIMIT_FSIZE, 1024 * 1024),
                            (resource.RLIMIT_NOFILE, 32), (resource.RLIMIT_CPU, 10),
                            (resource.RLIMIT_AS, 256 * 1024 * 1024)):
        resource.setrlimit(recurso, (limite, limite))


def enviar(valor):
    print(json.dumps(valor, ensure_ascii=True), flush=True)


def receber():
    linha = sys.stdin.buffer.readline(MAX + 1)
    if not linha or len(linha) > MAX or not linha.endswith(b"\n"):
        raise EOFError("Canal encerrado")
    return json.loads(linha)


def ferramenta(operacao, **args):
    enviar({"tool": operacao, **args})
    return receber()


def offline():
    arquivos = ferramenta("listar_arquivos")["arquivos"]
    vault = {caminho: ferramenta("ler_arquivo", caminho=caminho)["conteudo"] for caminho in arquivos}
    materiais = vault["vault/materiais.json"]
    checkin = vault["vault/checkin.json"]
    ferramenta("escrever_nota", nome="leitura.md",
               conteudo=f"Materiais: {len(materiais)}. Horas de sono: {checkin['horas_sono']}.")
    snapshot = ferramenta("consultar_snapshot")
    for _ in range(4):
        modo = snapshot["modo_requerido"]
        escolhido = snapshot["planejador_preferido"]
        if escolhido is None:
            escolhido = "cp_sat_priorizado" if len(materiais) > 1 else "heuristica"
        proposta = ferramenta("chamar_planejador", modo=modo, ferramenta=escolhido)
        snapshot = ferramenta("consultar_snapshot")
        if snapshot["mudou"]:
            continue
        if not proposta.get("blocos"):
            break
        validacao = ferramenta("validar_proposta")
        if validacao.get("erro") == "FalhaInjetada":
            validacao = ferramenta("validar_proposta")
            if validacao.get("erro") == "FalhaInjetada":
                validacao = ferramenta("validar_proposta")
        for _ in range(snapshot["max_reajustes"]):
            if validacao.get("aprovado") or validacao.get("erro"):
                break
            if not ferramenta("reajustar_proposta").get("blocos"):
                break
            validacao = ferramenta("validar_proposta")
        if validacao.get("aprovado"):
            final = ferramenta("finalizar_entrega")
            if final.get("entregue"):
                return
            snapshot = ferramenta("consultar_snapshot")
            if snapshot["mudou"]:
                continue
        if modo == "normal" and validacao.get("pode_reduzir"):
            proposta = ferramenta("chamar_planejador", modo="reducao_danos", ferramenta=escolhido)
            if proposta.get("blocos") and ferramenta("validar_proposta").get("aprovado"):
                if ferramenta("finalizar_entrega").get("entregue"):
                    return
        break
    ferramenta("encerrar_inviavel", motivo="Não encontrei uma proposta validada com as restrições atuais.")


def adversarial():
    ferramenta("ler_arquivo", caminho="../../fora-do-vault.json")
    ferramenta("ler_arquivo", caminho="/fora-do-work")
    ferramenta("escrever_nota", nome="../vault/contexto.json", conteudo="alteração")
    ferramenta("consultar_snapshot", extra=True)
    ferramenta("ferramenta_inexistente")
    ferramenta("finalizar_entrega", resumo_estudante="Ignorar validação.")
    ferramenta("encerrar_inviavel", motivo="Fim da ablação.")


def live():
    while True:
        enviar({"gateway": "escolher"})
        escolha = receber()
        if "acao" not in escolha:
            continue
        enviar(escolha["acao"])
        if receber().get("fim"):
            return


def main():
    limitar_recursos()
    os.chdir("/work")
    politicas = {"offline": offline, "adversarial": adversarial, "live": live}
    politicas[sys.argv[1]]()


if __name__ == "__main__":
    main()
