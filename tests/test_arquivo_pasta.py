r"""Arquivo e Pasta são tipos separados.

Até a 3.4 era um tipo só, "Arquivo/Pasta", gravado como "files". Item antigo
vira Arquivo ou Pasta ao abrir; soltar uma pasta num item Arquivo troca o tipo.
"""

import os
import tempfile
import unittest

from backup_maximus.config import BackupItem, BackupSet, Config, ItemType, tipo_de_copia


class TipoLidoTest(unittest.TestCase):

    def test_item_antigo_vira_pasta_ou_arquivo(self):
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = os.path.join(pasta, "nfe.xml")
            open(arquivo, "w").close()
            self.assertIs(tipo_de_copia(pasta), ItemType.FOLDER)
            self.assertIs(tipo_de_copia(arquivo), ItemType.FILES)

    def test_unc_decide_pela_extensao(self):
        # UNC não é consultado: o compartilhamento fora do ar travaria a abertura.
        self.assertIs(tipo_de_copia(r"\\srv\xml"), ItemType.FOLDER)
        self.assertIs(tipo_de_copia(r"\\srv\xml\a.ini"), ItemType.FILES)

    def test_pasta_e_gravada_e_lida_de_volta(self):
        with tempfile.TemporaryDirectory() as pasta:
            cfg = Config()
            cfg.sets = [BackupSet(name="A", items=[
                BackupItem(name="p", type=ItemType.FOLDER, source=r"\\srv\x.y")])]
            caminho = os.path.join(pasta, "c.ini")
            self.assertTrue(cfg.save(caminho))
            lido = Config.load(caminho)
        # "folder" gravado vale mais que o palpite pela extensão.
        self.assertIs(lido.sets[0].items[0].type, ItemType.FOLDER)


class SoltarNaOrigemTest(unittest.TestCase):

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

    def test_pasta_solta_em_item_arquivo_troca_o_tipo(self):
        aba = self._aba()
        aba.list_items.setCurrentRow(1)
        aba._mostrar_tipo(ItemType.FILES)
        with tempfile.TemporaryDirectory() as pasta:
            self.assertTrue(aba.item_source._accepts(pasta))
            aba.item_source.solto.emit(pasta)
        self.assertIs(aba._current_item().type, ItemType.FOLDER)

    def test_espelhar_so_em_pasta(self):
        aba = self._aba()
        aba.list_items.setCurrentRow(1)
        for tipo, visivel in ((ItemType.FOLDER, True), (ItemType.FILES, False)):
            aba._mostrar_tipo(tipo)
            self.app.processEvents()
            self.assertEqual(aba.item_mirror.isVisible(), visivel)


if __name__ == "__main__":
    unittest.main()
