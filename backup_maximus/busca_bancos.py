r"""Procura arquivos de banco de dados nos discos deste computador.

Complementa a detecção pelos servidores (aliases do Firebird, catálogo do
SQL Server): acha o banco que ninguém registrou — o .fdb aberto por caminho,
o .mdf desanexado, o .mdb do Access, a pasta de DBFs, o banco do MySQL.

Percorre as pastas com `os.scandir`, que já devolve o tipo de cada entrada
sem uma consulta a mais ao disco: em torno de um milhão de entradas leva de
10 a 30 s. Pastas do sistema e de programas que só guardam bancos de
exemplo ou de cache ficam de fora — a lista precisa caber numa tela.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from typing import Callable

#: Extensão -> família. O que cada família vira está em `ui/alias_dialog.py`.
FAMILIAS = {
    ".fdb": "Firebird", ".gdb": "Firebird", ".ib": "Firebird",
    ".mdf": "SQL Server",
    ".mdb": "Access", ".accdb": "Access",
    ".sqlite": "SQLite", ".sqlite3": "SQLite", ".db3": "SQLite",
    ".dbf": "DBF",
    ".ibd": "MySQL", ".frm": "MySQL", ".myd": "MySQL",
}

#: Pastas que nunca têm o banco de um cliente — ou têm milhares que não são.
_PULAR = {
    "windows", "$recycle.bin", "system volume information", "$windows.~bt",
    "$windows.~ws", "recovery", "msocache", "perflogs", "config.msi",
    "appdata",            # cache de navegador e de aplicativos (SQLite aos milhares)
    "node_modules", ".git", "__pycache__", "site-packages",
    "windowsapps", "winsxs", "installer",
}

#: Bancos que vêm com o próprio servidor ou programa, não com o cliente.
_DE_SISTEMA = {
    "security.fdb", "security2.fdb", "security3.fdb", "security4.fdb",
    "security5.fdb", "security.gdb", "isc4.gdb", "help.fdb", "help.gdb",
    "master.mdf", "model.mdf", "msdbdata.mdf", "mssqlsystemresource.mdf",
    "tempdb.mdf", "model_msdbdata.mdf", "model_replicatedmaster.mdf",
}

#: Esquemas internos do MySQL: o mysqldump de cliente não os inclui.
_MYSQL_SISTEMA = {"mysql", "performance_schema", "sys", "information_schema"}


@dataclass
class Achado:
    """Um banco encontrado: arquivo, ou pasta (DBF e MySQL guardam uma tabela por arquivo)."""
    familia: str
    caminho: str
    tamanho: int = 0
    modificado: float = 0.0
    arquivos: int = 1

    @property
    def pasta(self) -> bool:
        return self.familia in ("DBF", "MySQL")


@dataclass
class Progresso:
    vistos: int = 0
    pasta_atual: str = ""
    cancelar: threading.Event = field(default_factory=threading.Event)


def unidades() -> list[str]:
    """Discos fixos com sistema de arquivos montado."""
    try:
        from . import winapi
        DRIVE_FIXED = 3
        return [d.letter for d in winapi.drives() if d.kind == DRIVE_FIXED and d.ready]
    except (OSError, AttributeError):
        return ["C:\\"]


def _pular(nome: str) -> bool:
    n = nome.lower()
    return n in _PULAR or n.startswith("$")


def procurar(raizes: list[str] | None = None,
             progresso: Progresso | None = None,
             ao_avancar: Callable[[Progresso], None] | None = None) -> list[Achado]:
    """Varre as raízes e devolve os bancos, maiores primeiro.

    `progresso.cancelar` interrompe na próxima pasta; o que já foi achado
    volta mesmo assim.
    """
    progresso = progresso or Progresso()
    arquivos: list[Achado] = []
    pastas: dict[tuple[str, str], Achado] = {}
    pilha = list(raizes if raizes is not None else unidades())
    while pilha and not progresso.cancelar.is_set():
        atual = pilha.pop()
        progresso.pasta_atual = atual
        try:
            entradas = os.scandir(atual)
        except OSError:
            continue
        with entradas:
            for e in entradas:
                progresso.vistos += 1
                try:
                    if e.is_dir(follow_symlinks=False):
                        if not _pular(e.name):
                            pilha.append(e.path)
                        continue
                    familia = FAMILIAS.get(os.path.splitext(e.name)[1].lower())
                    if familia is None or e.name.lower() in _DE_SISTEMA:
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if familia in ("DBF", "MySQL"):
                    if familia == "MySQL" and \
                            os.path.basename(atual).lower() in _MYSQL_SISTEMA:
                        continue
                    grupo = pastas.get((familia, atual))
                    if grupo is None:
                        grupo = pastas[(familia, atual)] = Achado(
                            familia, atual, 0, 0.0, 0)
                    grupo.tamanho += st.st_size
                    grupo.arquivos += 1
                    grupo.modificado = max(grupo.modificado, st.st_mtime)
                else:
                    arquivos.append(Achado(familia, e.path, st.st_size, st.st_mtime))
        if ao_avancar is not None:
            ao_avancar(progresso)
    achados = arquivos + list(pastas.values())
    achados.sort(key=lambda a: a.tamanho, reverse=True)
    return achados


#: Pedaços de caminho que indicam cópia, não o banco em uso.
_COPIA = ("backup", "bkp", "copia", "cópia", "old", "antigo", "migra", "temp",
          "teste", "test", "exemplo", "example", "sample", "staging", "original",
          "limpo", "lixo")


def parece_copia(caminho: str) -> bool:
    """O caminho (pastas e nome) tem uma palavra de cópia.

    Por palavra, não por trecho: "old" dentro de "Folder" não é cópia;
    "99-MIGRACAO", "Backups" e "FINANCEIRO - Copia.FDB" são.
    """
    import re
    sem_extensao = os.path.splitext(caminho)[0].lower()
    palavras = re.split(r"[^0-9a-zà-ú]+", sem_extensao)
    return any(w.startswith(p) for w in palavras if w for p in _COPIA)
