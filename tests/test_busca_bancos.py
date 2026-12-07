"""Procurar no disco: bancos que nenhum servidor registrou.

O .fdb aberto por caminho, o .mdf desanexado e o .mdb do Access não estão em
aliases.conf nem no catálogo de uma instância: só aparecem procurando nos
discos. Cada família vira o item que a copia direito.
"""

import os
import tempfile
import unittest
from unittest import mock

from backup_maximus import busca_bancos as bb
from backup_maximus.config import ItemType
from backup_maximus.ui import alias_dialog as ad


def _grava(raiz, rel, tamanho=100):
    caminho = os.path.join(raiz, rel)
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "wb") as f:
        f.write(b"\0" * tamanho)
    return caminho


class ProcurarTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _familias(self):
        return {(a.familia, os.path.relpath(a.caminho, self.raiz))
                for a in bb.procurar([self.raiz])}

    def test_acha_cada_familia(self):
        _grava(self.raiz, r"Sistema\DADOS.FDB")
        _grava(self.raiz, r"Sql\Loja.mdf")
        _grava(self.raiz, r"Access\vendas.accdb")
        _grava(self.raiz, r"App\cache.sqlite")
        self.assertEqual(self._familias(), {
            ("Firebird", r"Sistema\DADOS.FDB"), ("SQL Server", r"Sql\Loja.mdf"),
            ("Access", r"Access\vendas.accdb"), ("SQLite", r"App\cache.sqlite")})

    def test_dbf_e_mysql_agrupam_por_pasta(self):
        for n in ("CLIENTES.DBF", "PRODUTOS.DBF", "VENDAS.DBF"):
            _grava(self.raiz, os.path.join("Clipper", n), 10)
        _grava(self.raiz, r"mysql_data\loja\pedidos.ibd", 7)
        _grava(self.raiz, r"mysql_data\loja\itens.ibd", 3)
        achados = {a.familia: a for a in bb.procurar([self.raiz])}
        self.assertEqual(achados["DBF"].arquivos, 3)
        self.assertEqual(achados["DBF"].tamanho, 30)
        self.assertTrue(achados["DBF"].caminho.endswith("Clipper"))
        self.assertEqual(achados["MySQL"].arquivos, 2)
        self.assertEqual(achados["MySQL"].tamanho, 10)

    def test_pula_sistema_e_bancos_que_vem_com_o_servidor(self):
        _grava(self.raiz, r"AppData\Local\x\cache.sqlite")
        _grava(self.raiz, r"$Recycle.Bin\velho.fdb")
        _grava(self.raiz, r"node_modules\pkg\t.db3")
        _grava(self.raiz, r"Firebird\security3.fdb")
        _grava(self.raiz, r"MSSQL\DATA\master.mdf")
        _grava(self.raiz, r"mysql_data\mysql\user.ibd")
        _grava(self.raiz, r"Sistema\DADOS.FDB")
        self.assertEqual(self._familias(), {("Firebird", r"Sistema\DADOS.FDB")})

    def test_maiores_primeiro(self):
        _grava(self.raiz, r"a\pequeno.fdb", 10)
        _grava(self.raiz, r"b\grande.fdb", 1000)
        nomes = [os.path.basename(a.caminho) for a in bb.procurar([self.raiz])]
        self.assertEqual(nomes, ["grande.fdb", "pequeno.fdb"])

    def test_cancelar_para_e_devolve_o_que_achou(self):
        _grava(self.raiz, r"a\x.fdb")
        p = bb.Progresso()
        p.cancelar.set()
        self.assertEqual(bb.procurar([self.raiz], p), [])

    def test_parece_copia_por_palavra(self):
        for c in (r"C:\Backups\DADOS.FDB", r"C:\99-MIGRACAO\X.FDB",
                  r"C:\Sistema\FINANCEIRO - Copia.FDB", r"D:\old\a.mdb",
                  r"C:\Sistema\DADOS_TESTE.FDB"):
            self.assertTrue(bb.parece_copia(c), c)
        for c in (r"C:\Folder\DADOS.FDB", r"C:\Sistema\Dados\LOJA.FDB",
                  r"C:\Gold\a.mdb"):
            self.assertFalse(bb.parece_copia(c), c)


class ViraItemTest(unittest.TestCase):

    def test_firebird_pelo_caminho_no_servidor_local(self):
        b = ad.do_disco(bb.Achado("Firebird", r"C:\Sistema\DADOS.FDB", 10**6),
                        r"C:\Firebird\bin\gbak.exe")
        item = b.item(b.nome, por_pasta=True)
        self.assertIs(item.type, ItemType.FIREBIRD)
        self.assertEqual(item.source, r"C:\Sistema\DADOS.FDB")
        self.assertEqual((item.host, item.port, item.user),
                         ("LOCALHOST", "3050", "SYSDBA"))
        self.assertEqual(item.tool_path, r"C:\Firebird\bin\gbak.exe")
        self.assertTrue(b.marcado)

    def test_access_sqlite_e_mdf_desanexado_sao_copia_de_arquivo(self):
        for fam, c in (("Access", r"C:\X\a.mdb"), ("SQLite", r"C:\X\a.db3"),
                       ("SQL Server", r"D:\Antigos\Loja.mdf")):
            b = ad.do_disco(bb.Achado(fam, c, 10**6), "")
            self.assertIs(b.tipo, ItemType.FILES, fam)
            self.assertEqual(b.origem, c)

    def test_dbf_e_a_pasta_e_entra_desmarcado(self):
        b = ad.do_disco(bb.Achado("DBF", r"C:\Clipper", 10**6, 0, 12), "")
        self.assertIs(b.tipo, ItemType.DBF)
        self.assertEqual(b.origem, r"C:\Clipper")
        self.assertEqual(b.nome, "Clipper")
        self.assertFalse(b.marcado)

    def test_mysql_vira_o_nome_do_banco(self):
        b = ad.do_disco(bb.Achado("MySQL", r"C:\mysql\data\loja", 10**6, 0, 4), "")
        self.assertIs(b.tipo, ItemType.MYSQL)
        self.assertEqual(b.origem, "loja")

    def test_copia_pequeno_e_instancia_parada_entram_desmarcados(self):
        copia = ad.do_disco(bb.Achado("Firebird", r"C:\Backup\D.FDB", 10**6), "")
        vazio = ad.do_disco(bb.Achado("Firebird", r"C:\S\D.FDB", 100), "")
        parada = ad.do_disco(bb.Achado(
            "SQL Server", r"C:\Program Files\MSSQL15.X\MSSQL\DATA\Loja.mdf", 10**7), "")
        self.assertFalse(copia.marcado)
        self.assertFalse(vazio.marcado)
        self.assertFalse(parada.marcado)
        self.assertIn("parada", parada.dica)

    def test_nome_repetido_ganha_a_pasta(self):
        usados = {"dados"}
        b = ad.do_disco(bb.Achado("Firebird", r"C:\Loja2\DADOS.FDB", 10**6), "")
        self.assertEqual(ad._nome_unico(b, usados), "DADOS (Loja2)")
        usados.add("dados (loja2)")
        self.assertEqual(ad._nome_unico(b, usados), "DADOS (Loja2) 2")


class GbakPeloOdsTest(unittest.TestCase):
    """Duas instalações na mesma máquina: o .fdb de 2.5 vai pelo gbak da 2.5."""

    def test_escolhe_a_instalacao_pelo_cabecalho(self):
        import struct
        from backup_maximus import firebird_aliases as fbal
        insts = [fbal.FirebirdInstance("r5", "5.0", "c", "gbak5"),
                 fbal.FirebirdInstance("r25", "2.5", "c", "gbak25")]
        with tempfile.TemporaryDirectory() as tmp:
            def banco(nome, ods):
                c = os.path.join(tmp, nome)
                with open(c, "wb") as f:
                    f.write(bytes([1]) + b"\0" * 15
                            + struct.pack("<HH", 16384, 0x8000 | ods) + b"\0" * 100)
                return c
            self.assertEqual(fbal.gbak_para(banco("v25.fdb", 11), insts), "gbak25")
            self.assertEqual(fbal.gbak_para(banco("v5.fdb", 13), insts), "gbak5")
            self.assertEqual(fbal.gbak_para(_grava(tmp, "lixo.fdb"), insts), "gbak5")


class DialogoTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_achados_ja_conhecidos_nao_repetem(self):
        alias = ad.Banco("LOJA", "Firebird 2.5", "ok", r"C:\Sistema\LOJA.FDB",
                         True, 10**6, ItemType.FIREBIRD, "LOJA")
        with mock.patch.object(ad, "detectar", lambda: ([alias], [])), \
                mock.patch.object(ad.fbal, "find_instances", lambda: []), \
                mock.patch.object(ad.dbdump, "arquivos_sql_anexados",
                                  lambda: {os.path.normcase(r"C:\Sql\Ativo.mdf")}):
            d = ad.AliasDialog(nomes_existentes={"LOJA"})
            d._mostrar_achados([
                bb.Achado("Firebird", r"c:\sistema\loja.fdb", 10**6),
                bb.Achado("SQL Server", r"C:\Sql\Ativo.mdf", 10**6),
                bb.Achado("Firebird", r"C:\Outro\LOJA.FDB", 10**6),
            ], interrompida=False)
            nomes = [b.caminho for b in d._todos()]
            self.assertEqual(nomes, [r"C:\Sistema\LOJA.FDB", r"C:\Outro\LOJA.FDB"])
            d._accept()
            self.assertEqual([i.name for i in d.chosen], ["LOJA (Sistema)", "LOJA (Outro)"])


if __name__ == "__main__":
    unittest.main()
