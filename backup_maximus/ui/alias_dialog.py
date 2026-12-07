"""Escolha de bancos detectados neste computador.

Digitar o caminho de um .fdb ou o nome de uma instância à mão é a parte mais
chata e mais sujeita a erro de configurar um backup. Os servidores já sabem
onde os bancos estão — o Firebird pelos aliases, o SQL Server pelo catálogo
de cada instância — e este diálogo transforma o que for marcado em itens.

Banco que nenhum servidor registrou (o .fdb aberto por caminho, o .mdf
desanexado, o Access, a pasta de DBFs) só aparece procurando nos discos:
o botão "Procurar no disco" faz isso em segundo plano (`busca_bancos`).
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QHeaderView, QTreeWidgetItem

from .. import busca_bancos, dbdump, util
from .. import firebird_aliases as fbal
from ..config import BackupItem, ItemType
from . import forms, widgets

_ROLE_BANCO = Qt.UserRole + 1

#: Abaixo disso é banco vazio ou de modelo: entra desmarcado.
_PEQUENO = 64 * 1024


@dataclass
class Banco:
    """Uma linha da lista: o que se vê e o item que ela vira."""
    nome: str
    servidor: str          # "Firebird 2.5", "SQL Server · localhost\SQL2019", "No disco · Access"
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
    marcado: bool | None = None    # None = marcado se existe
    dica: str = ""

    def item(self, nome: str, por_pasta: bool) -> BackupItem:
        pasta = _safe_folder(nome)
        return BackupItem(
            name=nome,
            type=self.tipo,
            source=self.origem,
            subfolder=pasta if por_pasta else "",
            output_name=f"{pasta}{self.tipo.dump_ext}" if self.tipo.dump_ext else "",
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
    """Bancos registrados nos servidores e os avisos de instâncias fora do ar."""
    bancos = [_do_firebird(a) for a in fbal.discover()]
    sql, avisos = dbdump.descobrir_sql()
    sqlcmd = dbdump.sqlcmd_local() if sql else ""
    bancos += [_do_sql(b, sqlcmd) for b in sql]
    return bancos, avisos


def do_disco(achado: busca_bancos.Achado, gbak: str) -> Banco:
    """O que um arquivo achado no disco vira como item.

    Firebird e MySQL passam pela ferramenta do servidor (dump consistente
    com o banco aberto); Access, SQLite e .mdf desanexado não têm servidor e
    são copiados como arquivo; DBF é a pasta com as tabelas.
    """
    c, fam = achado.caminho, achado.familia
    nome = os.path.splitext(os.path.basename(c))[0] if not achado.pasta \
        else os.path.basename(c.rstrip("\\"))
    status = util.format_bytes(achado.tamanho)
    if achado.pasta:
        status += f" · {achado.arquivos} arquivos"
    copia = busca_bancos.parece_copia(c)
    marcado = not copia and achado.tamanho >= _PEQUENO
    dica = "Parece cópia ou teste pelo nome; confira antes de marcar." if copia else ""
    base = dict(nome=nome, servidor=f"No disco · {fam}", status=status, caminho=c,
                existe=True, tamanho=achado.tamanho, marcado=marcado, dica=dica)

    if fam == "Firebird":
        # Pelo servidor local e pelo caminho: o gbak aceita caminho no lugar do alias.
        return Banco(**base, tipo=ItemType.FIREBIRD, origem=c, host="LOCALHOST",
                     port="3050", user="SYSDBA", tool_path=gbak)
    if fam == "MySQL":
        return Banco(**base, tipo=ItemType.MYSQL, origem=nome, host="localhost",
                     port="3306", user="root")
    if fam == "DBF":
        # Pastas de DBF são muitas num servidor de sistema antigo: quem usa
        # marca as suas.
        base["marcado"] = False
        return Banco(**base, tipo=ItemType.DBF, origem=c)
    if fam == "SQL Server":
        # Anexado a uma instância parada: o arquivo é dela, e quem copia é o
        # backup do SQL Server, não a cópia de arquivo.
        if "\\mssql\\data\\" in c.lower():
            base["marcado"] = False
            base["dica"] = ("Arquivo de uma instância do SQL Server parada: "
                            "inicie o serviço e use a detecção do SQL Server.")
        else:
            base["dica"] = base["dica"] or ("Banco desanexado: copiado como "
                                            "arquivo, junto com o .ldf se houver.")
    if fam == "SQLite":
        base["marcado"] = False
    return Banco(**base, tipo=ItemType.FILES, origem=c)


class AliasDialog(QDialog):
    def __init__(self, parent=None, nomes_existentes: set[str] | None = None):
        super().__init__(parent)
        self.chosen: list[BackupItem] = []
        self._existentes = {n.lower() for n in (nomes_existentes or set())}
        self._busca: busca_bancos.Progresso | None = None
        self._resultado: list[busca_bancos.Achado] | None = None
        self._avisos: list[str] = []
        self._timer = QTimer(self)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._acompanhar_busca)

        self.ui = forms.load("dialog_aliases")()
        self.ui.setupUi(self)

        tree = self.ui.tree
        tree.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        tree.header().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        tree.header().setSectionResizeMode(3, QHeaderView.Stretch)
        tree.itemChanged.connect(lambda *_a: self._update_count())

        self.ui.btnRescan.clicked.connect(self._scan)
        self.ui.btnDisk.clicked.connect(self._alternar_busca)
        self.ui.btnAll.clicked.connect(lambda: self._set_all(True))
        self.ui.btnNone.clicked.connect(lambda: self._set_all(False))
        self.ui.btnAdd.clicked.connect(self._accept)
        self.ui.btnCancel.clicked.connect(self.reject)

        self._scan()

    # ------------------------------------------------------------- varredura
    def _scan(self) -> None:
        self.ui.tree.clear()
        bancos, self._avisos = detectar()
        for banco in bancos:
            self._adicionar(banco)
        self._atualizar_intro()
        self._update_count()

    def _adicionar(self, banco: Banco) -> None:
        node = QTreeWidgetItem([banco.nome, banco.servidor, banco.status,
                                banco.caminho])
        node.setFlags(node.flags() | Qt.ItemIsUserCheckable)
        # Banco sem arquivo aqui (alias de outra máquina) ou fora de linha
        # (SQL Server OFFLINE) entra desmarcado: alguém precisa decidir.
        marcado = banco.existe if banco.marcado is None else banco.marcado
        node.setCheckState(0, Qt.Checked if marcado else Qt.Unchecked)
        node.setIcon(0, widgets.dot_icon(
            widgets.DOT_OK if banco.existe else widgets.DOT_BAD))
        if not banco.existe:
            node.setForeground(2, widgets.muted_color())
            node.setToolTip(0, "Não está disponível neste computador agora. "
                               "Pode ser um banco em outro servidor.")
        if banco.dica:
            for col in range(4):
                node.setToolTip(col, banco.dica)
        node.setToolTip(3, banco.caminho)
        node.setData(0, _ROLE_BANCO, banco)
        self.ui.tree.addTopLevelItem(node)

    def _todos(self) -> list[Banco]:
        tree = self.ui.tree
        return [tree.topLevelItem(i).data(0, _ROLE_BANCO)
                for i in range(tree.topLevelItemCount())]

    def _atualizar_intro(self) -> None:
        bancos = self._todos()
        fora = ("<br>Fora do ar: " + "; ".join(self._avisos) + ".") if self._avisos else ""
        if not bancos:
            self.ui.lblIntro.setText(
                "Nenhum banco registrado nos servidores. O Firebird lista os do "
                "<b>aliases.conf</b> / <b>databases.conf</b>; o SQL Server, os "
                "de cada instância em execução. Banco aberto por caminho, "
                "Access ou DBF aparece em <b>Procurar no disco</b>." + fora)
            return
        servidores = {b.servidor for b in bancos}
        self.ui.lblIntro.setText(
            f"{len(bancos)} banco(s) em {len(servidores)} origem(ns). Marque os "
            f"que devem entrar neste conjunto. Faltou algum? "
            f"<b>Procurar no disco</b> acha os que nenhum servidor registrou." + fora)

    # -------------------------------------------------------- busca no disco
    def _alternar_busca(self) -> None:
        if self._busca is not None:
            self._busca.cancelar.set()
            return
        self._busca = busca_bancos.Progresso()
        self._resultado = None
        progresso = self._busca

        def trabalho():
            achados = busca_bancos.procurar(progresso=progresso)
            self._resultado = achados

        threading.Thread(target=trabalho, daemon=True).start()
        self.ui.btnDisk.setText("Parar busca")
        self.ui.btnRescan.setEnabled(False)
        self._timer.start()

    def _acompanhar_busca(self) -> None:
        busca = self._busca
        if busca is None:
            return
        if self._resultado is None:
            pasta = util.truncate(busca.pasta_atual, 70)
            self.ui.lblCount.setText(
                f"procurando… {busca.vistos:,} itens vistos · {pasta}".replace(",", "."))
            return
        self._timer.stop()
        achados, self._busca = self._resultado, None
        self.ui.btnDisk.setText("Procurar no disco")
        self.ui.btnRescan.setEnabled(True)
        self._mostrar_achados(achados, interrompida=busca.cancelar.is_set())

    def _mostrar_achados(self, achados, interrompida: bool) -> None:
        # O que já está na lista (alias, banco anexado) não aparece de novo.
        conhecidos = {os.path.normcase(os.path.normpath(b.caminho))
                      for b in self._todos() if b.caminho}
        if any(a.familia == "SQL Server" for a in achados):
            conhecidos |= dbdump.arquivos_sql_anexados()
        instancias = fbal.find_instances()
        novos = 0
        for achado in achados:
            if os.path.normcase(os.path.normpath(achado.caminho)) in conhecidos:
                continue
            gbak = fbal.gbak_para(achado.caminho, instancias)                 if achado.familia == "Firebird" else ""
            self._adicionar(do_disco(achado, gbak))
            novos += 1
        self._atualizar_intro()
        self._update_count()
        if interrompida:
            self.ui.lblCount.setText(f"busca interrompida · {novos} banco(s) no disco · "
                                     + self.ui.lblCount.text())

    def _parar(self) -> None:
        if self._busca is not None:
            self._busca.cancelar.set()
        self._timer.stop()

    def reject(self) -> None:
        self._parar()
        super().reject()

    def closeEvent(self, event) -> None:
        self._parar()
        super().closeEvent(event)

    # ------------------------------------------------------------- marcação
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
        if self._busca is not None:
            return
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
        self._parar()
        por_pasta = self.ui.chkSubfolder.isChecked()
        usados = set(self._existentes)
        self.chosen = []
        for banco in chosen:
            nome = _nome_unico(banco, usados)
            usados.add(nome.lower())
            self.chosen.append(banco.item(nome, por_pasta))
        self.accept()


def _nome_unico(banco: Banco, usados: set[str]) -> str:
    """DADOS.FDB aparece em várias pastas; dois itens com o mesmo nome iriam
    para a mesma subpasta e um .fbk sobrescreveria o outro."""
    if banco.nome.lower() not in usados:
        return banco.nome
    pai = os.path.basename(os.path.dirname(banco.caminho.rstrip("\\")))
    candidato = f"{banco.nome} ({pai})" if pai else banco.nome
    n = 2
    nome = candidato
    while nome.lower() in usados:
        nome = f"{candidato} {n}"
        n += 1
    return nome


def _safe_folder(name: str) -> str:
    """Nome de banco vira nome de pasta/arquivo: tira o que o Windows recusa."""
    cleaned = "".join("_" if ch in '<>:"/\\|?*' else ch for ch in name).strip()
    return cleaned.rstrip(". ") or "banco"


def pick(parent=None, nomes_existentes: set[str] | None = None) -> list[BackupItem]:
    """Abre o diálogo e devolve os itens escolhidos (vazio se cancelou)."""
    dialog = AliasDialog(parent, nomes_existentes)
    if dialog.exec() != QDialog.Accepted:
        return []
    return dialog.chosen
