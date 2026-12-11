"""Portão em processo para um único escritor por estudante."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Condition, local
from typing import Literal, TypeVar

FaseWriteGate = Literal["open", "draining", "closed"]
T = TypeVar("T")


class WriteGateError(RuntimeError):
    pass


@dataclass(frozen=True)
class EstadoWriteGate:
    phase: FaseWriteGate = "open"
    active: bool = False


class WriteGate:
    def __init__(self):
        self._condicao = Condition()
        self._titulares = local()
        self._estados: dict[str, EstadoWriteGate] = {}

    def snapshot(self, estudante_id: str) -> EstadoWriteGate:
        with self._condicao:
            return self._estados.get(estudante_id, EstadoWriteGate())

    def escrita_ativa_nesta_thread(self, estudante_id: str) -> bool:
        return estudante_id in getattr(self._titulares, "ids", ())

    @contextmanager
    def escrita(self, estudante_id: str) -> Iterator[None]:
        with self._condicao:
            estado = self.snapshot(estudante_id)
            if estado.phase != "open":
                raise WriteGateError("A escrita na agenda está drenando ou encerrada.")
            if estado.active:
                raise WriteGateError("Já há uma escrita em andamento para este estudante.")
            self._estados[estudante_id] = EstadoWriteGate("open", True)
        ids = getattr(self._titulares, "ids", frozenset())
        self._titulares.ids = ids | {estudante_id}
        try:
            yield
        finally:
            self._titulares.ids = ids
            with self._condicao:
                fase = self._estados[estudante_id].phase
                if fase == "open":
                    del self._estados[estudante_id]
                else:
                    self._estados[estudante_id] = EstadoWriteGate(fase)
                self._condicao.notify_all()

    def run(self, estudante_id: str, operacao: Callable[[], T]) -> T:
        with self.escrita(estudante_id):
            return operacao()

    def drain(self, estudante_id: str, *, force: bool = False) -> None:
        if type(force) is not bool:
            raise ValueError("A drenagem forçada exige um booleano explícito.")
        with self._condicao:
            estado = self.snapshot(estudante_id)
            if estado.phase == "closed":
                return
            self._estados[estudante_id] = EstadoWriteGate("draining", estado.active)
            if estado.active and force:
                raise WriteGateError("A requisição ativa precisa terminar antes de encerrar a escrita.")
            self._condicao.wait_for(lambda: not self._estados[estudante_id].active)
            self._estados[estudante_id] = EstadoWriteGate("closed")
