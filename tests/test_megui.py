r"""As regras do MegUI que dá para conferir sem olhar a tela.

Cada teste corresponde a um jeito conhecido de a assinatura se perder aos
poucos: uma cor literal que sobrevive à troca de tema, um segundo botão de
acento, um peso 600 que a fonte não tem, um canto de 8px.
"""

import glob
import os
import re
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(RAIZ, "backup_maximus", "ui")
DESIGNER = os.path.join(RAIZ, "designer")

HEX = re.compile(r"#[0-9A-Fa-f]{6}\b")


def _ler(caminho: str) -> str:
    with open(caminho, encoding="utf-8") as fh:
        return fh.read()


def _acentos(ui: str) -> int:
    return len(re.findall(r'name="role"[^>]*>\s*<string[^>]*>accent<', _ler(ui)))


class SemCorLiteralTest(unittest.TestCase):

    def test_nenhuma_cor_fora_dos_tokens(self):
        # Cor literal é exatamente o que fica ilegível quando o tema muda.
        achados = []
        for caminho in glob.glob(os.path.join(UI, "*.py")):
            if os.path.basename(caminho) == "megui_tokens.py":
                continue
            for n, linha in enumerate(_ler(caminho).splitlines(), 1):
                if HEX.search(linha):
                    achados.append(f"{os.path.basename(caminho)}:{n}")
        self.assertEqual(achados, [])

    def test_nenhum_estilo_local(self):
        # setStyleSheet num widget ganha da folha global e escapa do tema.
        achados = []
        for caminho in glob.glob(os.path.join(UI, "*.py")):
            for n, linha in enumerate(_ler(caminho).splitlines(), 1):
                if ".setStyleSheet(" in linha and "stylesheet()" not in linha:
                    achados.append(f"{os.path.basename(caminho)}:{n}")
        self.assertEqual(achados, [])

    def test_ui_sem_stylesheet_embutido(self):
        achados = [os.path.basename(u)
                   for u in glob.glob(os.path.join(DESIGNER, "*.ui"))
                   if 'name="styleSheet"' in _ler(u)]
        self.assertEqual(achados, [])


class UmAcentoPorTelaTest(unittest.TestCase):

    def test_cada_formulario_tem_no_maximo_um(self):
        for ui in glob.glob(os.path.join(DESIGNER, "*.ui")):
            with self.subTest(ui=os.path.basename(ui)):
                self.assertLessEqual(_acentos(ui), 1)

    def test_janela_principal_com_a_aba_de_backups(self):
        # A aba Backups vive dentro da janela principal: as duas somam uma tela.
        total = (_acentos(os.path.join(DESIGNER, "main_window.ui"))
                 + _acentos(os.path.join(DESIGNER, "tab_backups.ui")))
        self.assertEqual(total, 1)


class FolhaDeEstiloTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            raise unittest.SkipTest("PySide6 nao instalado")
        cls.app = QApplication.instance() or QApplication([])
        from backup_maximus.ui import theme
        cls.theme = theme
        cls.folhas = []
        for escuro in (False, True):
            theme.set_dark(escuro)
            cls.folhas.append(theme.stylesheet())
        theme.set_dark(False)

    def test_tres_pesos(self):
        from backup_maximus.ui.megui_tokens import PESOS
        for folha in self.folhas:
            pesos = {int(p) for p in re.findall(r"font-weight:\s*(\d+)", folha)}
            self.assertLessEqual(pesos, set(PESOS))
            self.assertNotRegex(folha, r"font-weight:\s*(bold|normal)")

    def test_raios_saem_dos_tokens(self):
        # Pílula = metade da altura de controle; subcontrole de campo, raio
        # concêntrico; o resto, os raios do MegUI. O progresso arredonda o
        # trilho de 16px, fora do controle padrão.
        from backup_maximus.ui.megui_tokens import DENSIDADES, RAIOS
        validos = {RAIOS["base"], RAIOS["campo"], RAIOS["cartao"],
                   DENSIDADES[self.theme.DENSIDADE]["alturaControle"] // 2,
                   RAIOS["campo"] - 1 - self.theme._RECUO, 4, 7, 8, 0}
        for folha in self.folhas:
            raios = {int(r) for r in re.findall(r"radius:\s*(\d+)px", folha)}
            self.assertTrue(raios)
            self.assertLessEqual(raios, validos)

    def test_spinbox_com_setas_do_tema(self):
        # Sem a imagem, o Qt desenha a seta nativa — preta nos dois temas.
        for folha in self.folhas:
            self.assertIn("QSpinBox::up-arrow", folha)
            self.assertIn("QSpinBox::down-arrow", folha)

    def test_nenhum_campo_numerico_sem_setas(self):
        achados = [os.path.basename(u)
                   for u in glob.glob(os.path.join(DESIGNER, "*.ui"))
                   if "NoButtons" in _ler(u)]
        self.assertEqual(achados, [])

    def test_subcontrole_dentro_do_contorno(self):
        # Na origem `border` o botão cobre o contorno e o hover vaza no canto.
        for folha in self.folhas:
            self.assertNotIn("subcontrol-origin: border", folha)

    def test_sem_sombra_nem_gradiente(self):
        for folha in self.folhas:
            self.assertNotIn("gradient", folha)
            self.assertNotIn("shadow", folha)

    def test_acento_puro_so_como_fundo_da_acao_primaria(self):
        # No escuro o acento puro como linha dá 1,5:1; linha usa accent_linha.
        from backup_maximus.ui.megui_tokens import ESCURO
        usos = [linha.strip() for linha in self.folhas[1].splitlines()
                if ESCURO.accent in linha]
        self.assertTrue(usos)
        for linha in usos:
            self.assertTrue(linha.startswith("background:"), linha)

    def test_fontes_embarcadas_carregam(self):
        from PySide6.QtGui import QFontDatabase
        self.assertTrue(self.theme.carregar_fontes())
        familias = set(QFontDatabase.families())
        self.assertIn(self.theme.FAMILIA_UI, familias)
        self.assertIn(self.theme.FAMILIA_MONO, familias)


class IconeTest(unittest.TestCase):
    """Um arquivo de ícone para executável, instalador, janela e bandeja."""

    ICO = os.path.join(UI, "Logo_backup_maximus.ico")

    def test_ico_com_tamanhos_pequenos(self):
        # Barra de tarefas e bandeja usam 16-32px; só o de 256 sai borrado.
        import struct
        with open(self.ICO, "rb") as fh:
            dados = fh.read()
        quantos = struct.unpack("<H", dados[4:6])[0]
        lados = {dados[6 + 16 * i] or 256 for i in range(quantos)}
        self.assertLessEqual({16, 32, 48, 256}, lados)

    def test_exe_e_instalador_usam_o_mesmo_arquivo(self):
        spec = _ler(os.path.join(RAIZ, "BackupMaximus.spec"))
        iss = _ler(os.path.join(RAIZ, "installer", "BackupMaximus.iss"))
        self.assertIn("'backup_maximus', 'ui', 'Logo_backup_maximus.ico'", spec)
        self.assertIn(r"backup_maximus\ui\Logo_backup_maximus.ico", iss)

    def test_janela_recebe_o_icone(self):
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            raise unittest.SkipTest("PySide6 nao instalado")
        from backup_maximus.ui import theme
        app = QApplication.instance() or QApplication([])
        theme.iniciar(app, False)
        self.assertFalse(app.windowIcon().isNull())


class MolduraTest(unittest.TestCase):
    """Barra de título própria em toda janela; botão compacto sem brilho."""

    @classmethod
    def setUpClass(cls):
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            raise unittest.SkipTest("PySide6 nao instalado")
        from backup_maximus.ui import theme
        cls.app = QApplication.instance() or QApplication([])
        theme.iniciar(cls.app, False)

    def _mostrar(self, janela):
        janela.show()
        self.addCleanup(janela.close)
        self.app.processEvents()
        return janela

    def test_dialogo_ganha_barra_so_com_fechar(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QDialog
        d = QDialog()
        d.setWindowTitle("Backup Maximus — Acesso restrito")
        self._mostrar(d)
        self.assertTrue(d.windowFlags() & Qt.WindowType.FramelessWindowHint)
        barra = d._megui_barra
        self.assertEqual(barra.app.text(), "Backup Maximus")
        self.assertEqual(barra.contexto.text(), "Acesso restrito")
        from backup_maximus.ui.moldura import BotaoJanela
        self.assertEqual([b.tipo for b in barra.findChildren(BotaoJanela)], ["fechar"])

    def test_janela_redimensionavel_maximiza(self):
        from PySide6.QtWidgets import QWidget
        from backup_maximus.ui.moldura import BotaoJanela
        w = self._mostrar(QWidget())
        tipos = [b.tipo for b in w._megui_barra.findChildren(BotaoJanela)]
        self.assertEqual(tipos, ["minimizar", "maximizar", "fechar"])

    def test_titulo_acompanha_a_janela(self):
        from PySide6.QtWidgets import QWidget
        w = self._mostrar(QWidget())
        w.setWindowTitle("Backup Maximus — Executando")
        self.assertEqual(w._megui_barra.contexto.text(), "Executando")

    def test_conteudo_nao_perde_altura(self):
        # Quem fixou o tamanho no Designer ganha a barra por cima, não por dentro.
        from PySide6.QtWidgets import QDialog
        from backup_maximus.ui.moldura import ALTURA, BORDA
        d = QDialog()
        d.setFixedSize(300, 200)
        self._mostrar(d)
        self.assertEqual(d.size().toTuple(), (300 + 2 * BORDA, 200 + ALTURA + 2 * BORDA))

    def test_titulo_do_aviso_nao_corta(self):
        from PySide6.QtWidgets import QMessageBox
        m = QMessageBox(QMessageBox.Icon.Warning, "Backup Maximus — Aviso", "x")
        self._mostrar(m)
        self.app.processEvents()
        self.assertGreaterEqual(m.width(), m._megui_barra.minimumSizeHint().width())

    def test_botao_de_acento_sem_brilho(self):
        from PySide6.QtWidgets import QPushButton
        b = QPushButton("OK")
        b.setProperty("role", "accent")
        self._mostrar(b)
        self.assertIsNone(b.graphicsEffect())

    def test_escotilha_devolve_a_moldura_do_windows(self):
        from unittest import mock
        from backup_maximus.ui import moldura
        with mock.patch.dict(os.environ, {moldura.ESCOTILHA: "1"}):
            self.assertTrue(moldura.nativa())


if __name__ == "__main__":
    unittest.main()
