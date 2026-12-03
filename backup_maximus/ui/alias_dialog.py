"""Escolha de bancos detectados neste computador: Firebird e SQL Server.

Digitar o caminho de um .fdb ou o nome de uma instância à mão é a parte mais
chata e mais sujeita a erro de configurar um backup. Os servidores já sabem
onde os bancos estão — o Firebird pelos aliases, o SQL Server pelo catálogo
de cada instância — e este diálogo transforma o que for marcado em itens.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHeaderView, QTreeWidgetItem

from .. import dbdump, util
from .. import firebird_aliases as fbal
from ..config import BackupItem, ItemType
from . import forms, widgets

_ROLE_BANCO = Qt.UserRole + 1


@dataclass
class Banco:
    """Uma linha da lista: o que se vê e o item que ela vira."""
    nome: str
    servidor: str          # "Firebird 2.5", "SQL Server · localhost\SQL2019"
    status: str
    caminho: str
    existe: bool
    tamanho: int
    tipo: ItemType
    origem: str
    host: str = ""
    port: str = ""
    user: str = ""
    tool_path: str = ""

    def item(self, por_pasta: bool) -> BackupItem:
        pasta = _safe_folder(self.nome)
        return BackupItem(
            name=self.nome,
            type=self.tipo,
            source=self.origem,
            subfolder=pasta if por_pasta else "",
            output_name=f"{pasta}{self.tipo.dump_ext}",
            host=self.host,
            port=self.port,
            user=self.user,
            tool_path=self.tool_path,
        )


def _do_firebird(alias: fbal.FirebirdAlias) -> Banco:
    # A origem é o alias, não o caminho: é assim que o gbak resolve pelo
    # servidor, e continua valendo se o banco mudar de pasta.
    return Banco(alias.name, alias.instance.label, alias.status, alias.path,
                 alias.exists, alias.size, ItemType.FIREBIRD, alias.name,
                 host="LOCALHOST", port="3050", user="SYSDBA",
                 tool_path=alias.instance.gbak)


def _do_sql(banco: dbdump.BancoSql, sqlcmd: str) -> Banco:
    # Sem usuário: entra com a conta do Windows que roda o backup, que é como
    # a instância local costuma estar configurada.
    return Banco(banco.nome, f"SQL Server · {banco.servidor}", banco.status,
                 banco.arquivo, banco.online, banco.tamanho, ItemType.SQLSERVER,
                 banco.nome, host=banco.servidor, tool_path=sqlcmd)


def detectar() -> tuple[list[Banco], list[str]]:
    """Todos os bancos deste computador e os avisos de instâncias fora do ar."""
    bancos = [_do_firebird(a) for a in fbal.discover()]
    sql, avisos = dbdump.descobrir_sql()
    sqlcmd = dbdump.sqlcmd_local() if sql else ""
    bancos += [_do_sql(b, sqlcmd) for b in sql]
    return bancos, avisos


class AliasDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.chosen: list[BackupItem] = []

        self.ui = forms.load("dialog_aliases")()
        self.ui.setupUi(self)

        tree = self.ui.tree
        tree.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        tree.header().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        tree.header().setSectionResizeMode(3, QHeaderView.Stretch)
        tree.itemChanged.connect(lambda *_a: self._update_count())

        self.ui.btnRescan.clicked.connect(self._scan)
        self.ui.btnAll.clicked.connect(lambda: self._set_all(True))
        self.ui.btnNone.clicked.connect(lambda: self._set_all(False))
        self.ui.btnAdd.clicked.connect(self._accept)
        self.ui.btnCancel.clicked.connect(self.reject)

        self._scan()

    # ------------------------------------------------------------- varredura
    def _scan(self) -> None:
        tree = self.ui.tree
        tree.clear()
        bancos, avisos = detectar()
        fora = ("<br>Fora do ar: " + "; ".join(avisos) + ".") if avisos else ""

        if not bancos:
            self.ui.lblIntro.setText(
                "Nenhum banco encontrado. O Firebird lista os bancos do "
                "<b>aliases.conf</b> (2.5) / <b>databases.conf</b> (3 ou "
                "superior); o SQL Server, os de cada instância em execução. "
                "Também dá para criar o item à mão." + fora
            )
            self.ui.btnAdd.setEnabled(False)
            self._update_count()
            return

        servidores = {b.servidor for b in bancos}
        self.ui.lblIntro.setText(
            f"{len(bancos)} banco(s) em {len(servidores)} servidor(es). Marque "
            f"os que devem entrar neste conjunto." + fora
        )
        self.ui.btnAdd.setEnabled(True)

        for banco in bancos:
            node = QTreeWidgetItem([banco.nome, banco.servidor, banco.status,
                                    banco.caminho])
            node.setFlags(node.flags() | Qt.ItemIsUserCheckable)
            # Banco sem arquivo aqui (alias de outra máquina) ou fora de linha
            # (SQL Server OFFLINE) entra desmarcado: alguém precisa decidir.
            node.setCheckState(0, Qt.Checked if banco.existe else Qt.Unchecked)
            node.setIcon(0, widgets.dot_icon(
                widgets.DOT_OK if banco.existe else widgets.DOT_BAD))
            if not banco.existe:
                node.setForeground(2, widgets.muted_color())
                node.setToolTip(0, "Não está disponível neste computador agora. "
                                   "Pode ser um banco em outro servidor.")
            node.setData(0, _ROLE_BANCO, banco)
            tree.addTopLevelItem(node)

        self._update_count()

    def _set_all(self, checked: bool) -> None:
        tree = self.ui.tree
        for index in range(tree.topLevelItemCount()):
            tree.topLevelItem(index).setCheckState(
                0, Qt.Checked if checked else Qt.Unchecked)

    def _marcados(self) -> list[Banco]:
        tree = self.ui.tree
        result = []
        for index in range(tree.topLevelItemCount()):
            node = tree.topLevelItem(index)
            if node.checkState(0) == Qt.Checked:
                result.append(node.data(0, _ROLE_BANCO))
        return result

    def _update_count(self) -> None:
        chosen = self._marcados()
        total = sum(b.tamanho for b in chosen if b.existe)
        if chosen:
            self.ui.lblCount.setText(
                f"{len(chosen)} marcado(s) · {util.format_bytes(total)} de bancos"
            )
        else:
            self.ui.lblCount.setText("nenhum marcado")
        self.ui.btnAdd.setEnabled(bool(chosen))

    # ------------------------------------------------------------- resultado
    def _accept(self) -> None:
        chosen = self._marcados()
        if not chosen:
            return
        por_pasta = self.ui.chkSubfolder.isChecked()
        self.chosen = [b.item(por_pasta) for b in chosen]
        self.accept()


def _safe_folder(name: str) -> str:
    """Nome de banco vira nome de pasta/arquivo: tira o que o Windows recusa."""
    cleaned = "".join("_" if ch in '<>:"/\\|?*' else ch for ch in name).strip()
    return cleaned.rstrip(". ") or "banco"


def pick(parent=None) -> list[BackupItem]:
    """Abre o diálogo e devolve os itens escolhidos (vazio se cancelou)."""
    dialog = AliasDialog(parent)
    if dialog.exec() != QDialog.Accepted:
        return []
    return dialog.chosen
