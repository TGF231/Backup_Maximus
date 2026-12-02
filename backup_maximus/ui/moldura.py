r"""Moldura própria do MegUI: a barra de título é desenhada pelo programa.

Vale para toda janela do programa — principal, progresso, lembrete, diálogos
e avisos (QMessageBox) — sem que cada tela precise saber disso: um filtro de
eventos da aplicação troca a moldura no `Polish`, que o Qt envia logo antes
da primeira exibição, quando ainda dá para mudar as flags sem a janela piscar
com a moldura do Windows.

A barra (`BarraTitulo`, 44px dos tokens) mostra o ícone, o nome do programa
em peso forte e o contexto — o que vem depois do "—" no título da janela —
em ink2, e os botões de janela que fazem sentido para ela: diálogo só fecha;
janela comum minimiza; janela redimensionável também maximiza.

A janela fica sem moldura do Windows e usa `startSystemMove` e
`startSystemResize`, que mantêm o Aero Snap. `BACKUP_MAXIMUS_BARRA_NATIVA=1`
no ambiente devolve a moldura do Windows, para separar em um minuto um
problema do programa de um problema da barra.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QStyle,
    QStyleOptionToolButton, QToolButton, QWidget,
)

from . import theme
from .megui_tokens import ESPACO, LAYOUT

ESCOTILHA = "BACKUP_MAXIMUS_BARRA_NATIVA"
ALTURA = LAYOUT["barraTitulo"]
BORDA = 1                                   # contorno da janela, megui-border
REDIM = ESPACO["1"] + ESPACO["meio"]        # faixa de 6px nas bordas
_SEPARADOR = " — "
_MAX = 16777215


def nativa() -> bool:
    return os.environ.get(ESCOTILHA) == "1"


def _redimensionavel(janela: QWidget) -> bool:
    return (janela.minimumWidth() != janela.maximumWidth()
            or janela.minimumHeight() != janela.maximumHeight())


class BotaoJanela(QToolButton):
    """Minimizar, maximizar, fechar: fundo pelo QSS, traço pintado no tema."""

    def __init__(self, tipo: str, rotulo: str, parent: QWidget):
        super().__init__(parent)
        self.tipo = tipo
        self.setToolTip(rotulo)
        self.setAccessibleName(rotulo)
        self.setProperty("role", "botaoJanela")
        self.setProperty("perigo", tipo == "fechar")
        lado = ALTURA - ESPACO["3"]
        self.setFixedSize(lado, lado)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def paintEvent(self, _evento) -> None:
        p = QPainter(self)
        opcao = QStyleOptionToolButton()
        self.initStyleOption(opcao)
        self.style().drawComplexControl(QStyle.ComplexControl.CC_ToolButton, opcao, p, self)
        paleta = theme.current()
        if self.underMouse():
            cor = paleta.on_accent if self.tipo == "fechar" else paleta.ink
        else:
            cor = paleta.ink2
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(cor), 1.0))
        c = QPointF(self.width() / 2, self.height() / 2)
        m = ESPACO["1"] + 1                                   # meio-lado de 5px
        if self.tipo == "minimizar":
            p.drawLine(QPointF(c.x() - m, c.y()), QPointF(c.x() + m, c.y()))
        elif self.tipo == "maximizar":
            p.drawRect(QRectF(c.x() - m + 0.5, c.y() - m + 0.5, 2 * m - 1, 2 * m - 1))
        else:
            p.drawLine(QPointF(c.x() - m, c.y() - m), QPointF(c.x() + m, c.y() + m))
            p.drawLine(QPointF(c.x() + m, c.y() - m), QPointF(c.x() - m, c.y() + m))
        p.end()


class BarraTitulo(QWidget):
    def __init__(self, janela: QWidget):
        super().__init__(janela)
        self._janela = janela
        self.setProperty("role", "barraTitulo")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(ALTURA)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(ESPACO["4"], 0, ESPACO["2"], 0)
        lay.setSpacing(ESPACO["2"])

        self.icone = QLabel()
        lado = ESPACO["4"]
        self.icone.setPixmap(QApplication.windowIcon().pixmap(lado, lado))
        self.app = QLabel()
        self.app.setProperty("role", "app")
        self.contexto = QLabel()
        self.contexto.setProperty("role", "contexto")
        lay.addWidget(self.icone)
        lay.addWidget(self.app)
        lay.addSpacing(ESPACO["1"])
        lay.addWidget(self.contexto, 1)

        dialogo = isinstance(janela, QDialog)
        botoes = []
        if not dialogo:
            botoes.append(("minimizar", "Minimizar", janela.showMinimized))
            if _redimensionavel(janela):
                botoes.append(("maximizar", "Maximizar", self.alternar_maximizar))
        botoes.append(("fechar", "Fechar", janela.close))
        for tipo, rotulo, acao in botoes:
            botao = BotaoJanela(tipo, rotulo, self)
            botao.clicked.connect(acao)
            lay.addWidget(botao)
        self.atualizar_titulo()

    def atualizar_titulo(self) -> None:
        titulo = self._janela.windowTitle()
        app, _, contexto = titulo.partition(_SEPARADOR)
        self.app.setText(app)
        self.contexto.setText(contexto)

    def alternar_maximizar(self) -> None:
        j = self._janela
        j.showNormal() if j.isMaximized() else j.showMaximized()

    def mousePressEvent(self, evento) -> None:
        if evento.button() == Qt.MouseButton.LeftButton:
            self._janela.windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, evento) -> None:
        if evento.button() == Qt.MouseButton.LeftButton \
                and not isinstance(self._janela, QDialog) \
                and _redimensionavel(self._janela):
            self.alternar_maximizar()


def _elegivel(obj) -> bool:
    return (obj.isWidgetType() and obj.isWindow()
            and obj.windowType() in (Qt.WindowType.Window, Qt.WindowType.Dialog)
            and obj.property("moldura") is None)


def _vestir(janela: QWidget) -> None:
    """Troca a moldura do Windows pela barra MegUI. Uma vez por janela."""
    janela.setProperty("moldura", True)
    # O contorno de 1px vem da folha (`*[moldura="true"]`); sem fundo
    # estilizado uma janela QWidget simples não desenha borda de QSS.
    janela.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    janela.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
    barra = BarraTitulo(janela)
    janela._megui_barra = barra
    # O conteúdo desce a altura da barra. Quem fixou tamanho no Designer
    # (janela principal, diálogos) ganha a mesma altura de volta: o espaço
    # do conteúdo é o mesmo de antes, como era com a barra do Windows.
    dx, dy = 2 * BORDA, ALTURA + 2 * BORDA
    janela.setContentsMargins(BORDA, ALTURA + BORDA, BORDA, BORDA)
    if janela.minimumWidth() > 0:
        janela.setMinimumWidth(janela.minimumWidth() + dx)
    if janela.maximumWidth() < _MAX:
        janela.setMaximumWidth(janela.maximumWidth() + dx)
    if janela.minimumHeight() > 0:
        janela.setMinimumHeight(janela.minimumHeight() + dy)
    if janela.maximumHeight() < _MAX:
        janela.setMaximumHeight(janela.maximumHeight() + dy)
    if janela.testAttribute(Qt.WidgetAttribute.WA_Resized):
        janela.resize(janela.width() + dx, janela.height() + dy)
    _posicionar(janela)


def _janela_de(handle) -> QWidget | None:
    for w in QApplication.topLevelWidgets():
        if w.property("moldura") and w.windowHandle() is handle:
            return w
    return None


def _posicionar(janela: QWidget) -> None:
    barra = getattr(janela, "_megui_barra", None)
    if barra is not None:
        borda = 0 if janela.isMaximized() else BORDA
        # Aviso curto (QMessageBox) mede só o texto e cortaria o título:
        # a barra inteira é o mínimo de largura de qualquer janela.
        precisa = barra.minimumSizeHint().width() + 2 * borda
        if janela.width() < precisa and not janela.isMaximized():
            janela.setMinimumWidth(precisa)
            if janela.maximumWidth() < precisa:
                janela.setMaximumWidth(precisa)
            janela.resize(precisa, janela.height())
            return
        barra.setGeometry(borda, borda, janela.width() - 2 * borda, ALTURA)
        barra.raise_()


class _Moldura(QObject):
    _CURSORES = {
        Qt.Edge.LeftEdge: Qt.CursorShape.SizeHorCursor,
        Qt.Edge.RightEdge: Qt.CursorShape.SizeHorCursor,
        Qt.Edge.TopEdge: Qt.CursorShape.SizeVerCursor,
        Qt.Edge.BottomEdge: Qt.CursorShape.SizeVerCursor,
    }

    def eventFilter(self, obj, evento) -> bool:
        tipo = evento.type()
        if tipo == QEvent.Type.Polish and _elegivel(obj):
            _vestir(obj)
        elif tipo in (QEvent.Type.Resize, QEvent.Type.WindowStateChange) \
                and obj.isWidgetType() and obj.property("moldura"):
            _posicionar(obj)
        elif tipo == QEvent.Type.WindowTitleChange and obj.isWidgetType() \
                and obj.property("moldura"):
            obj._megui_barra.atualizar_titulo()
        elif tipo in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress) \
                and obj.isWindowType():
            # Pega o mouse no QWindow, que recebe todo movimento antes de
            # qualquer widget e mesmo sem mouseTracking ligado.
            janela = _janela_de(obj)
            if janela is not None:
                return self._redimensionar(janela, evento)
        return False

    @staticmethod
    def _bordas(janela: QWidget, pos) -> Qt.Edge:
        if janela.isMaximized() or janela.isFullScreen() or not _redimensionavel(janela):
            return Qt.Edge(0)
        r = janela.rect()
        bordas = Qt.Edge(0)
        if pos.x() <= REDIM:
            bordas |= Qt.Edge.LeftEdge
        if pos.x() >= r.width() - REDIM:
            bordas |= Qt.Edge.RightEdge
        if pos.y() <= REDIM:
            bordas |= Qt.Edge.TopEdge
        if pos.y() >= r.height() - REDIM:
            bordas |= Qt.Edge.BottomEdge
        return bordas

    def _redimensionar(self, janela, evento) -> bool:
        pos = janela.mapFromGlobal(evento.globalPosition().toPoint())
        bordas = self._bordas(janela, pos)
        if evento.type() != QEvent.Type.MouseButtonPress:
            if evento.type() == QEvent.Type.MouseMove \
                    and evento.buttons() != Qt.MouseButton.NoButton:
                return False
            if bordas == Qt.Edge(0):
                if janela.property("_cursor_borda"):
                    janela.unsetCursor()
                    janela.setProperty("_cursor_borda", False)
                return False
            diagonal = {Qt.Edge.LeftEdge | Qt.Edge.TopEdge,
                        Qt.Edge.RightEdge | Qt.Edge.BottomEdge}
            anti = {Qt.Edge.RightEdge | Qt.Edge.TopEdge,
                    Qt.Edge.LeftEdge | Qt.Edge.BottomEdge}
            if bordas in diagonal:
                cursor = Qt.CursorShape.SizeFDiagCursor
            elif bordas in anti:
                cursor = Qt.CursorShape.SizeBDiagCursor
            else:
                cursor = self._CURSORES.get(bordas, Qt.CursorShape.ArrowCursor)
            janela.setCursor(cursor)
            janela.setProperty("_cursor_borda", True)
            return False
        if bordas != Qt.Edge(0) and evento.button() == Qt.MouseButton.LeftButton:
            janela.windowHandle().startSystemResize(bordas)
            return True
        return False


_filtro: _Moldura | None = None


def instalar(app: QApplication) -> None:
    """Liga a moldura própria para toda janela criada daqui em diante."""
    global _filtro
    if nativa() or _filtro is not None:
        return
    _filtro = _Moldura(app)
    app.installEventFilter(_filtro)
