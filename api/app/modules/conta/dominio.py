class ReautenticacaoNecessaria(Exception):
    pass


class ReautenticacaoGoogleNecessaria(ReautenticacaoNecessaria):
    pass


class ContaIndisponivelError(Exception):
    """Conta ausente ou indisponível para a operação."""
