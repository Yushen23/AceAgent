from html import escape

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTextBrowser,
    QVBoxLayout,
)

STYLE = """
QWidget {font: 14px "Microsoft YaHei UI"; color:#1c344b;}
QMainWindow,QDialog,QWidget#base {background:#f1f5f8;}
QFrame#side {background:#132c40;border-radius:14px}
QFrame#side QLabel{color:#bed1df}
QFrame#side QLabel#logo{color:#effffd;font-size:23px;font-weight:700;}
QFrame#panel{background:white;border:1px solid #dae5eb;border-radius:12px}
QLabel#head {font-size:17px;font-weight:600;color:#183447;}
QLabel#title{font-size:24px;font-weight:700}
QLabel#muted{font-size:13px;color:#536e81}
QLabel#pill{background:#d8eee9;color:#07645b;border-radius:6px;padding:6px 10px;font-weight:600}
QPushButton{background:white;border:1px solid #ccdce5;padding:8px 13px;border-radius:7px;font-weight:500}
QPushButton:hover{background:#e6f5f3;border-color:#53a797}
QPushButton#go{background:#08796d;color:white;border:1px solid #08796d;font-weight:600;}
QPushButton#go:hover{background:#00665c}
QFrame#side QPushButton{background:#21435c;color:#eaf9fd;border:0;text-align:left;padding:10px;}
QFrame#side QPushButton:checked,QFrame#side QPushButton:hover{background:#08796d}
QPushButton:disabled,QPushButton#go:disabled{background:#e7edf2;color:#8194a4;border:1px solid #dce4e9}
QLineEdit,QSpinBox,QComboBox,QPlainTextEdit{background:#f7fafc;border:1px solid #cfdfe9;border-radius:7px;padding:7px;selection-background-color:#08796d}
QPlainTextEdit:focus,QLineEdit:focus{border-color:#008775;background:white}
QTextBrowser,QScrollArea{background:white;border:none;}
QFrame#side QListWidget{color:#e1ebf1;background:transparent;border:none;outline:0;font-size:13px;}
QListWidget::item {padding:9px 6px;border-radius:5px}
QFrame#side QListWidget::item:selected{background:#2b536e}
QTabWidget::pane{border:0;background:white;}
QTabBar::tab{background:white;color:#517083;padding:9px 14px;border-bottom:2px solid #e8eef1;}
QTabBar::tab:selected{color:#007467;border-bottom:3px solid #007467;font-weight:600}
QTableWidget{background:white;border:0;gridline-color:#e7edf1;selection-background-color:#d6ece8;selection-color:#174859}
QHeaderView::section{background:#eef3f6;color:#425d72;border:none;padding:6px;}
QToolTip{background:white;color:#203747}
"""


def label(text, kind="muted", wrap=False):
    from PySide6.QtCore import Qt

    w = QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setText(text)
    w.setObjectName(kind)
    w.setWordWrap(wrap)
    return w


def button(text, fn, kind=""):
    w = QPushButton(text)
    w.setObjectName(kind)
    w.clicked.connect(fn)
    return w


def row(*items):
    layout = QHBoxLayout()
    layout.setSpacing(9)
    for w in items:
        if w is None:
            layout.addStretch()
        else:
            layout.addWidget(w)
    return layout


def panel(title="", kind="panel"):
    w = QFrame()
    w.setObjectName(kind)
    layout = QVBoxLayout(w)
    layout.setSpacing(11)
    layout.setContentsMargins(18, 18, 18, 18)
    if title:
        layout.addWidget(label(title, "head"))
    return w, layout


def edit(h, placeholder=""):
    w = QPlainTextEdit()
    w.setPlaceholderText(placeholder)
    if h:
        w.setFixedHeight(h)
    return w


def browser():
    w = QTextBrowser()
    w.setOpenLinks(False)
    return w


def card(title, value):
    return (
        '<p style="color:#087469;font-weight:600;margin-bottom:5px">'
        + escape(title)
        + '</p><p style="line-height:148%;margin-bottom:16px">'
        + escape(str(value)).replace("\n", "<br>")
        + "</p>"
    )


def spin(low, high, value):
    w = QSpinBox()
    w.setRange(low, high)
    w.setValue(value)
    return w
