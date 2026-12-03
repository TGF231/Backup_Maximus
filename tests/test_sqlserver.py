r"""SQL Server: backup que funciona sem administrador, e bancos detectados.

O BACKUP DATABASE grava o .bak com a conta do serviço (NT Service\MSSQL$...),
não com a de quem roda o programa. Essa conta não escreve na pasta de
montagem e o backup falhava com 3201 "Acesso negado" — sempre, numa
instalação padrão. A tela também mostrava servidor, usuário e ferramenta
para item de arquivo, onde nada disso existe.
"""

import os
import unittest
from unittest import mock

from backup_maximus import dbdump
from backup_maximus.config import BackupItem, ItemType


def _item(**kw):
    base = dict(name="ETrade", type=ItemType.SQLSERVER, source="ETrade",
                host="localhost\\SQL2019")
    base.update(kw)
    return BackupItem(**base)


class BackupSemAcessoTest(unittest.TestCase):

    def test_3201_libera_a_pasta_para_o_servico_e_repete(self):
        chamadas = []
        gravado = set()

        def falso(args, timeout=None, cwd=None):
            chamadas.append(args)
            if args[0] == "icacls":
                gravado.add("liberado")
                return 0, "processado"
            consulta = args[args.index("-Q") + 1]
            if "service_account" in consulta:
                return 0, "NT Service\\MSSQL$SQL2019"
            if consulta.startswith("BACKUP"):
                if "liberado" in gravado:
                    gravado.add("bak")
                    return 0, "BACKUP DATABASE successfully processed"
                return 1, "Msg 3201 Cannot open backup device. Operating system error 5"
            return 1, "?"

        with mock.patch.object(dbdump.util, "run_process", falso), \
                mock.patch.object(dbdump, "find_tool", lambda _i: "sqlcmd.exe"), \
                mock.patch.object(dbdump.os.path, "isfile",
                                  lambda _p: "bak" in gravado):
            ok, erro = dbdump._sqlserver(_item(), r"C:\BACKUP\ETRADE\ETrade.bak")
        self.assertTrue(ok, erro)
        icacls = [a for a in chamadas if a[0] == "icacls"]
        self.assertEqual(icacls, [["icacls", r"C:\BACKUP\ETRADE", "/grant",
                                   "NT Service\\MSSQL$SQL2019:(OI)(CI)M"]])
        self.assertEqual(sum("-Q" in a and a[a.index("-Q") + 1].startswith("BACKUP")
                             for a in chamadas), 2)

    def test_outro_erro_nao_mexe_em_permissao(self):
        chamadas = []

        def falso(args, timeout=None, cwd=None):
            chamadas.append(args[0])
            return 1, "Msg 911 Database 'X' does not exist"

        with mock.patch.object(dbdump.util, "run_process", falso), \
                mock.patch.object(dbdump, "find_tool", lambda _i: "sqlcmd.exe"), \
                mock.patch.object(dbdump, "instancias_sql_locais", lambda: []):
            ok, erro = dbdump._sqlserver(_item(), r"C:\BACKUP\X.bak")
        self.assertFalse(ok)
        self.assertIn("911", erro)
        self.assertNotIn("icacls", chamadas)

    def test_conta_padrao_quando_a_dmv_nao_responde(self):
        with mock.patch.object(dbdump.util, "run_process", lambda *a, **k: (1, "")):
            self.assertEqual(dbdump._conta_servico_sql(_item(), "sqlcmd.exe"),
                             "NT Service\\MSSQL$SQL2019")
            self.assertEqual(dbdump._conta_servico_sql(_item(host="localhost"), "s"),
                             "NT Service\\MSSQLSERVER")


class DescobrirTest(unittest.TestCase):

    def _descobrir(self, rodando):
        saida = ("ETrade|ONLINE|37945344|C:\\\\ETrade\\ETrade.mdf\n"
                 "Velho|OFFLINE|8192|C:\\Velho.mdf\n")
        with mock.patch.object(dbdump, "instancias_sql_locais",
                               lambda: ["SQL2019", "PARADA"]), \
                mock.patch.object(dbdump, "sqlcmd_local", lambda: "sqlcmd.exe"), \
                mock.patch.object(dbdump, "servico_rodando",
                                  lambda s: s in rodando), \
                mock.patch.object(dbdump.util, "run_process",
                                  lambda *a, **k: (0, saida)):
            return dbdump.descobrir_sql()

    def test_lista_os_bancos_e_avisa_instancia_parada(self):
        bancos, avisos = self._descobrir({"MSSQL$SQL2019"})
        self.assertEqual([(b.nome, b.servidor, b.online) for b in bancos],
                         [("ETrade", "localhost\\SQL2019", True),
                          ("Velho", "localhost\\SQL2019", False)])
        self.assertEqual(bancos[0].arquivo, os.path.normpath("C:\\ETrade\\ETrade.mdf"))
        self.assertEqual(avisos, ["localhost\\PARADA: serviço parado"])

    def test_consulta_sem_conflito_de_collation(self):
        # Sem COLLATE a concatenação falha (Msg 451) quando master e catálogo
        # usam collations diferentes — aconteceu no primeiro servidor testado.
        self.assertEqual(dbdump._BANCOS_SQL.count("COLLATE DATABASE_DEFAULT"), 3)


class TelaDoItemTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            raise unittest.SkipTest("PySide6 nao instalado")
        cls.app = QApplication.instance() or QApplication([])

    def _aba(self):
        from backup_maximus.ui import fitcheck
        from backup_maximus.ui.app import MainWindow
        janela = MainWindow(fitcheck._sample_config(), "x.ini", ".")
        janela.show()
        self.addCleanup(lambda: (setattr(janela, "dirty", False), janela.close()))
        return janela.tab_backups

    def test_menu_tipo_arquivos_primeiro_e_separados(self):
        aba = self._aba()
        textos = [aba.item_type.itemText(i) for i in range(aba.item_type.count())]
        self.assertEqual(textos, ["Arquivo/Pasta", "DBF", "", "Firebird",
                                  "SQL Server", "MySQL"])

    def test_campos_de_banco_so_em_item_de_banco(self):
        aba = self._aba()
        for linha, banco in ((0, True), (1, False)):     # Firebird, Arquivo/Pasta
            aba.list_items.setCurrentRow(linha)
            self.app.processEvents()
            self.assertEqual(aba._tipo().is_database, banco)
            for campo in aba.campos_banco:
                self.assertEqual(campo.isVisible(), banco, campo.objectName())
            self.assertEqual(aba.item_mirror.isVisible(), not banco)

    def test_trocar_o_tipo_grava_o_tipo_certo(self):
        aba = self._aba()
        aba.list_items.setCurrentRow(1)
        aba._mostrar_tipo(ItemType.SQLSERVER)
        self.assertIs(aba._current_item().type, ItemType.SQLSERVER)


if __name__ == "__main__":
    unittest.main()
