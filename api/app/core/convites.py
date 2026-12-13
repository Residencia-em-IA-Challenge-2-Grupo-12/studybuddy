"""Cadastro só para convidados (CADASTRO_CONVITES).

Lista separada por vírgula ou espaço: e-mails inteiros (`ana@exemplo.com`) ou domínios inteiros (`@exemplo.com`).
Vazia, o cadastro fica aberto, como no desenvolvimento. Em produção a lista é obrigatória (app/core/config.py):
o link público pode vazar sem que um estranho consiga criar conta e usar a GPU do grupo.
"""

import re

from app.core.config import settings

MENSAGEM = "O cadastro está aberto só para pessoas convidadas. Peça um convite ao grupo."


def _entradas(convites: str) -> set[str]:
    return {e.strip().lower() for e in re.split(r"[,\s]+", convites) if e.strip()}


def cadastro_aberto(convites: str | None = None) -> bool:
    return not _entradas(settings.cadastro_convites if convites is None else convites)


def email_convidado(email: str | None, convites: str | None = None) -> bool:
    entradas = _entradas(settings.cadastro_convites if convites is None else convites)
    if not entradas:
        return True
    email = (email or "").strip().lower()
    if "@" not in email:
        return False
    return email in entradas or "@" + email.rsplit("@", 1)[1] in entradas
