from __future__ import annotations

import html
import contextlib
import json
import traceback
import math
import os
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path

from PySide6.QtCore import QByteArray, QElapsedTimer, QPoint, QPointF, QSize, Qt, QTimer, QUrl, QRect, QRectF
from PySide6.QtGui import (QBrush, QColor, QDesktopServices, QFont, QFontDatabase, QFontMetrics, QIcon, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap, QTextCursor,
                           QShortcut)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWebEngineWidgets import QWebEngineView
from markdown_it import MarkdownIt
from mdit_py_plugins.tasklists import tasklists_plugin
from PySide6.QtWidgets import (QStyledItemDelegate, 
    QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
    QMessageBox, QPlainTextEdit, QTextEdit, QProgressBar, QPushButton, QScrollArea, QTextBrowser, QDockWidget,
    QSplitter, QStackedWidget, QSizePolicy, QStyle, QStyleOptionViewItem, QVBoxLayout, QWidget,
)

from connectors import CONNECTOR_TOOLS
from engine_runtime import (
    DATA, MODEL_DIR, TUNING, BenchWorker, ChatWorker, HardwareWorker, model_budget_gb, EngineStartWorker, HuggingFaceCatalogWorker, HuggingFaceSearchWorker, parse_repo_input,
    LocalEngine, ModelDownloadWorker, list_local_models, list_local_projectors,
    prepare_storage,
)
from agent_runtime import SKIP_DIRECTORIES, TEXT_EXTENSIONS, ApprovalRequest, AgentWorker, WORKSPACE
from qt_updater import UpdateCheckWorker, UpdateDownloadWorker, can_update, current_build, launch_apply
from imagegen_runtime import (
    IMAGE_CATALOG, IMAGE_MODEL_DIR, IMAGE_MODEL_SUFFIXES, OUTPUT_DIR, ImageGenWorker, default_params,
    engine_available, list_image_models, pick_image_file,
)
from app_icon import make_brand_icon
from desktop_shortcut import ensure_desktop_shortcut
from vision_runtime import ScreenCaptureOverlay, import_image

# 색은 웹 버전 Local AI Studio(local-ai-studio.html)의 :root 값을 그대로 가져왔다.
PALETTES = {
    "dark": dict(
        bg="#121316", side="#1a1c20", surface="#1a1c20", surface2="#202227", hover="#292c32",
        border="#2a2d33", text="#e8e9ec", muted="#9096a0", accent="#4d6ff0", accentHover="#6683f4",
        accentDis="#394d9b", accentSoft="rgba(77,111,240,0.14)", onAccent="#ffffff", userbg="#4d6ff0",
        ok="#4cc17f", warn="#e0a33c", danger="#ef6b5b", dangerSoft="rgba(239,107,91,0.14)",
    ),
    "light": dict(
        bg="#f5f6f8", side="#ffffff", surface="#ffffff", surface2="#f0f1f4", hover="#e9ebef",
        border="#e3e5ea", text="#1a1d23", muted="#6b7280", accent="#2f5bea", accentHover="#2549cb",
        accentDis="#a9b9f2", accentSoft="rgba(47,91,234,0.12)", onAccent="#ffffff", userbg="#2f5bea",
        ok="#1f8a4c", warn="#b7791f", danger="#c0392b", dangerSoft="rgba(192,57,43,0.10)",
    ),
}

QSS_TEMPLATE = """
* { font-family:'Pretendard','Pretendard Variable','Segoe UI','Malgun Gothic','Noto Sans KR',sans-serif; font-size:10pt; }
QWidget{color:@text;}
QMainWindow,QWidget#Root,QStackedWidget,QWidget#Page,QWidget#Messages{background:@bg;}
QLabel{background:transparent;}
QFrame#Sidebar{background:transparent;border:0;border-radius:0;}
QFrame#HistoryWrap{background:transparent;border:0;}
QPushButton#Nav{background:transparent;border:0;text-align:left;padding:9px 12px;border-radius:10px;color:@muted;}
QPushButton#Nav:hover{background:@tn;color:@text;}
QPushButton#Nav:checked{background:@tn;color:@text;font-weight:600;}
QPushButton#NewChat{background:@accent;border:0;border-radius:11px;color:@onAccent;font-weight:600;text-align:center;padding:8px 14px;}
QPushButton#NewChat:hover{background:@accentHover;}
QFrame#Top{background:transparent;border:0;}
QFrame#Composer{background:@surface;border:1px solid @border;border-radius:24px;}
QFrame#Card{background:@surface;border:1px solid @border;border-radius:14px;}
QLabel#Title{font-size:20pt;font-weight:650;letter-spacing:-.4px;}
QLabel#PageTitle{font-size:14pt;font-weight:650;}
QListWidget#History{background:transparent;border:0;}
QListWidget#History::item{padding:8px 10px;border-radius:9px;color:@muted;}
QListWidget#History::item:hover{background:@tn;color:@text;}
QListWidget#History::item:selected{background:@accSoft2;color:@accent;}
QPushButton#Quiet{background:transparent;border:0;color:@muted;padding:7px 12px;border-radius:12px;}
QPushButton#Quiet:hover{background:@tn;color:@text;}
QPushButton#Chip{background:@tn;border:0;border-radius:999px;padding:7px 14px;color:@muted;}
QPushButton#Chip:checked{background:@accSoft2;color:@accent;}
QLineEdit,QComboBox,QSpinBox{background:@fi;border:1px solid transparent;border-radius:10px;padding:7px 12px;min-height:22px;}
QLineEdit:focus,QComboBox:focus,QSpinBox:focus{border-color:@focus;}
QFrame#Composer QPlainTextEdit{background:transparent;border:0;padding:3px 4px;}
QFrame#Composer QPushButton#Send{min-width:34px;min-height:34px;}
QScrollBar:vertical{width:9px;}

QFrame#HistoryWrap{background:transparent;border:0;}
QFrame#Top{background:@bg;border:0;}
QLabel#Logo{background:@accent;color:@onAccent;border-radius:9px;font-size:14pt;}
QLabel#Brand{font-size:11.5pt;font-weight:600;}
QLabel#Title{font-size:18pt;font-weight:600;}
QLabel#PageTitle{font-size:13pt;font-weight:600;}
QLabel#Muted{color:@muted;}
QLabel#Section{color:@muted;font-size:8.5pt;font-weight:600;padding:12px 4px 4px 4px;}
QLabel#Pill{background:@tn;border:0;border-radius:12px;padding:8px 14px;color:@muted;}
QFrame#Card{background:@sf;border:1px solid @border;border-radius:12px;}
QFrame#Card QLabel{background:transparent;}
QLabel#CardTitle{font-size:11pt;font-weight:600;}
QFrame#Divider{background:@border;border:0;max-height:1px;min-height:1px;}
QFrame#Composer{background:@surface;border:1px solid @border;border-radius:24px;}
QFrame#Composer QPlainTextEdit{background:transparent;border:0;padding:2px 4px;selection-background-color:@accent;}
QFrame#Composer QPlainTextEdit:focus{border:0;}
QPlainTextEdit{background:@fi;border:2px solid transparent;border-radius:12px;padding:8px;selection-background-color:@accent;}
QPlainTextEdit:focus{border-color:@focus;}
QFrame#ToolCard{background:@sf;border:1px solid @border;border-radius:10px;}
QFrame#ModelCard{background:@sf;border:1px solid @border;border-radius:12px;}
QFrame#ModelCard:hover{background:@hv9;}
QFrame#ModelCard[rec="true"]{background:@recbg;}
QFrame#ModelCard[rec="true"]:hover{background:@recbg2;}
QFrame#ModelCard[dim="true"]:hover{background:@sf;}
QLabel#Tag{background:@tn;border:0;border-radius:10px;padding:2px 10px;color:@muted;font-size:8.5pt;}
QLabel#Tag[kind="ok"]{color:@ok;background:@okSoft;}
QLabel#Tag[kind="warn"]{color:@warn;background:@warnSoft;}
QLabel#Tag[kind="bad"]{color:@danger;background:@badSoft;}
QLabel#Tag[kind="rec"]{color:@accent;background:@accSoft2;}
QFrame#BubbleUser{background:@userbg;border:0;border-radius:18px 18px 4px 18px;}
QFrame#BubbleUser QLabel{color:#ffffff;}
QFrame#BubbleUser QLabel#Muted{color:rgba(255,255,255,0.75);}
QLabel#LogoMark{color:@accent;font-size:15pt;}
QFrame#BubbleAssistant{background:transparent;border:0;}
QPushButton{background:@tn;border:1px solid @border;border-radius:9px;padding:8px 14px;color:@text;font-weight:500;}
QPushButton:hover{background:@tn2;}
QPushButton:pressed{background:@tn2;}
QPushButton:disabled{color:@muted;background:@tn;}
QPushButton#Primary{background:@accent;border:0;border-radius:9px;color:@onAccent;font-weight:600;}
QPushButton#Primary:hover{background:@accentHover;}
QPushButton#Primary:disabled{background:@accentDis;color:@muted;}
QFrame#Composer QPushButton#Quiet,QFrame#Composer QPushButton#Chip{border-radius:17px;padding:0 14px;}
QPushButton#Send{background:@accent;border:0;border-radius:17px;color:@onAccent;font-size:13pt;font-weight:700;padding:0 8px;}
QPushButton#Send:hover{background:@accentHover;}
QPushButton#Ghost{background:@tn;border:0;color:@text;padding:7px 14px;border-radius:12px;font-weight:500;}
QPushButton#Ghost:hover{background:@tn2;}
QPushButton#Quiet{background:transparent;border:0;color:@muted;padding:7px 12px;border-radius:12px;font-weight:500;}
QPushButton#Quiet:hover{background:@tn;color:@text;}
QPushButton#Chip{background:@tn;border:0;border-radius:12px;padding:7px 14px;color:@muted;}
QPushButton#Chip:hover{background:@tn2;color:@text;}
QPushButton#Chip:checked{background:@accSoft2;color:@accent;}
QPushButton#Nav{background:transparent;border:0;text-align:left;padding:9px 12px;border-radius:8px;color:@muted;}
QPushButton#Nav:hover{background:@hover;color:@text;}
QPushButton#Nav:checked{background:@surface2;color:@text;font-weight:600;}
QPushButton#Danger{background:@tn;border:0;color:@danger;}
QPushButton#Danger:hover{background:@dangerSoft;}
QLineEdit,QComboBox,QSpinBox{background:@fi;border:2px solid transparent;border-radius:12px;padding:5px 12px;min-height:22px;}
QLineEdit:focus,QComboBox:focus,QSpinBox:focus{border-color:@focus;}
QComboBox:hover{background:@tn2;}
QComboBox::drop-down{border:0;width:28px;}
QComboBox::down-arrow{image:url(@arrow);width:12px;height:12px;}
QComboBox QAbstractItemView{background:@surface;border:1px solid @border;selection-background-color:@accentSoft;selection-color:@text;outline:0;padding:4px;}
QListWidget{background:transparent;border:0;outline:0;}
QListWidget::item{padding:8px 10px;border-radius:8px;}
QListWidget::item:hover{background:@hover;}
QListWidget::item:selected{background:@surface2;color:@text;}
QFrame#Card QListWidget{background:@surface2;border:1px solid @border;border-radius:10px;padding:4px;}
QProgressBar{background:@surface2;border:0;border-radius:4px;min-height:8px;max-height:8px;color:transparent;}
QProgressBar::chunk{background:@accent;border-radius:4px;}
QScrollArea{border:0;background:transparent;}
QScrollBar:vertical{background:transparent;width:12px;margin:2px;}
QScrollBar::handle:vertical{background:@border;border-radius:4px;min-height:32px;}
QScrollBar::handle:vertical:hover{background:@muted;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;width:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}
QToolTip{background:@surface2;color:@text;border:1px solid @border;padding:5px 8px;}
QDialog,QMessageBox{background:@surface;}
QMessageBox QPushButton{min-width:86px;}
QTextEdit{background:@surface2;border:1px solid @border;border-radius:8px;}

/* Native desktop recreation of the web app's visual system */
QWidget#Root,QWidget#Page,QWidget#Messages{background:@bg;}
QFrame#Card,QFrame#ModelCard,QFrame#ToolCard{border-radius:12px;}
QFrame#Card{background:@surface;border:1px solid @border;}
QLabel#CardTitle{font-size:11pt;font-weight:600;}
QPushButton#Primary{border-radius:8px;padding:9px 16px;}
QPushButton#Ghost,QPushButton#Chip{border-radius:8px;}
QPushButton#Chip{padding:5px 14px;}
QLineEdit,QComboBox,QSpinBox,QPlainTextEdit{border-radius:8px;}
QFrame#Composer{border-radius:24px;}
QLabel#Title{font-size:16pt;font-weight:700;}
QLabel#PageTitle{font-size:14pt;font-weight:650;}
QPushButton#Nav{border-radius:8px;padding:9px 12px;}
QListWidget::item{border-radius:8px;padding:7px 10px;}
QScrollBar:vertical{width:9px;margin:2px;}

/* Web Local AI Studio agent UI — final Qt mapping */
QWidget#Root,QWidget#Page,QWidget#Messages,QStackedWidget{background:@bg;}
QFrame#Sidebar{background:@surface;border:1px solid @border;border-radius:18px;}
QFrame#ChatTop{background:transparent;border:0;}
QFrame#Composer{background:@surface;border:1px solid @border;border-radius:28px;}
QFrame#Card,QFrame#ModelCard{background:@surface;border:1px solid @border;border-radius:16px;}
QFrame#ToolCard{background:@sf;border:1px solid @border;border-radius:14px;}
QPushButton#Nav{background:transparent;border:0;text-align:left;padding:9px 12px;border-radius:12px;color:@muted;}
QPushButton#Nav:hover{background:@tn;color:@text;}
QPushButton#Nav:checked{background:@tn2;color:@text;font-weight:600;}
QPushButton#NewChat{background:@accent;border:0;border-radius:12px;color:@onAccent;font-weight:600;text-align:center;padding:9px 14px;}
QPushButton#Primary{background:@accent;border:0;border-radius:12px;color:@onAccent;font-weight:600;padding:9px 16px;}
QPushButton#Ghost,QPushButton#Quiet{border-radius:12px;}
QPushButton#Chip{background:@tn;border:0;border-radius:99px;padding:6px 13px;color:@muted;}
QPushButton#Chip:checked{background:@accSoft2;color:@accent;}
QPushButton#Attach{background:@bg;border:1px solid @border;border-radius:50%;padding:0;font-size:17pt;}
QPushButton#Attach:hover{background:@tn2;}
QPushButton#Send{background:@accent;border:0;border-radius:19px;color:@onAccent;font-size:16pt;font-weight:700;padding:0;}
QFrame#Composer QPlainTextEdit{background:transparent;border:0;border-radius:0;padding:8px 4px;selection-background-color:@accent;}
QFrame#Composer QPlainTextEdit:focus{border:0;}
QLineEdit,QComboBox,QSpinBox{background:@fi;border:1px solid transparent;border-radius:12px;padding:7px 12px;min-height:24px;}
QLineEdit:focus,QComboBox:focus,QSpinBox:focus{border-color:@focus;}
QPlainTextEdit,QTextEdit#ApprovalDetail{background:@fi;border:1px solid transparent;border-radius:12px;padding:8px;selection-background-color:@accent;}
QPlainTextEdit:focus{border-color:@focus;}
QListWidget#History{background:transparent;border:0;}
QListWidget#History::item{padding:8px 10px;border-radius:12px;color:@muted;}
QListWidget#History::item:hover{background:@tn;color:@text;}
QListWidget#History::item:selected{background:@tn2;color:@text;}
QFrame#BubbleUser{background:@userbg;border:0;border-radius:20px 20px 6px 20px;}
QFrame#BubbleAssistant{background:transparent;border:0;}
QLabel#Brand{font-size:13pt;font-weight:700;}
QLabel#LogoMark{font-size:15pt;color:@accent;}
QLabel#Title{font-size:18pt;font-weight:700;}
QLabel#PageTitle{font-size:13pt;font-weight:650;}
QLabel#CardTitle{font-size:11pt;font-weight:650;}
QLabel#Pill{background:transparent;border:0;border-radius:99px;padding:4px 8px;color:@muted;}
QLabel#Tag{border-radius:99px;padding:2px 9px;}
QFrame#Divider{background:@border;max-height:1px;min-height:1px;}
QPushButton{border-radius:12px;}
QListWidget::item{border-radius:12px;padding:8px 10px;}
QScrollBar:vertical{width:8px;margin:2px;background:transparent;}
QScrollBar::handle:vertical{background:@border;border-radius:4px;min-height:28px;}
/* Web page layouts translated to native Qt */
QFrame#SettingsRail{background:@surface;border:1px solid @border;border-radius:16px;}
QPushButton#SettingsNav{background:transparent;border:0;text-align:left;padding:9px 12px;border-radius:12px;color:@muted;}
QPushButton#SettingsNav:hover{background:@tn;color:@text;}
QPushButton#SettingsNav:checked{background:@tn2;color:@text;font-weight:600;}
QComboBox#ModelSelector{background:transparent;border:0;border-radius:10px;padding:6px 8px;font-size:11.25pt;font-weight:600;min-height:30px;}
QComboBox#ModelSelector:hover{background:@tn;}
QComboBox#ModelSelector::drop-down{width:22px;}
QPushButton#ViewToggle{background:@tn;border:0;border-radius:10px;padding:0;color:@muted;font-size:13pt;}
QPushButton#ViewToggle:checked{background:@surface2;color:@text;}
QFrame#Card{border-radius:16px;padding:0;}
QFrame#Composer{border-radius:28px;}
QPushButton#Nav{border-radius:12px;}
QPushButton#Primary{border-radius:12px;}
QPushButton#Ghost,QPushButton#Quiet{border-radius:12px;}
QPushButton#Chip{border-radius:99px;}
QLineEdit,QComboBox,QSpinBox{border-radius:12px;min-height:26px;}
QPlainTextEdit{border-radius:12px;}
QFrame#Card QLabel#Muted{line-height:1.5;}
QListWidget#LibraryGrid{background:transparent;border:0;outline:0;padding:4px;}
QListWidget#LibraryGrid{color:@text;}
QPushButton#TaskHead{background:transparent;border:0;text-align:left;padding:4px 2px;font-size:15px;color:@text;}
QLabel#TaskText{color:@muted;font-size:14px;background:transparent;}
QLabel#TaskTarget{color:@muted;font-size:12px;background:transparent;}
QFrame#TaskLine{background:@border;border:0;}
QListWidget#LibraryGrid::item{background:transparent;border:0;border-radius:12px;padding:6px;color:@text;}
QListWidget#LibraryGrid::item:hover{background:@tn;}
QListWidget#LibraryGrid::item:selected{background:@accSoft2;color:@text;}
QListWidget#LibraryFiles{background:@surface;border:1px solid @border;border-radius:14px;padding:5px;}
QPlainTextEdit#LibraryPreview{background:@surface;border:1px solid @border;border-radius:14px;padding:12px;}
QListWidget#ImageGallery{background:transparent;border:0;padding:2px;}
QListWidget#ImageGallery::item{background:@surface;border:1px solid @border;border-radius:12px;padding:5px;}
QListWidget#ImageGallery::item:selected{border:2px solid @accent;}
QLabel#ImageResult{background:@sf;border:1px solid @border;border-radius:14px;padding:12px;min-height:300px;}
QFrame#ModelCard{border-radius:16px;padding:2px;}
QFrame#ModelCard[rec="true"]{border:1px solid @accent;}
QFrame#ToolCard{border-radius:14px;}
QListWidget#InstalledModels{background:transparent;border:0;border-radius:14px;padding:2px;}
QListWidget#InstalledModels::item{background:@surface;border:1px solid @border;border-radius:12px;padding:12px 14px;margin:3px 2px;min-height:56px;}
QListWidget#InstalledModels::item:hover{border:1px solid @accent;}
QListWidget#InstalledModels::item:selected{background:@accSoft2;border:1px solid @accent;color:@text;}
QScrollArea{background:transparent;}
QLabel#Title{font-size:17pt;font-weight:700;}
QLabel#PageTitle{font-size:13pt;font-weight:650;}
/* WEB-AGENT: 웹 에이전트 화면에서 측정한 값 (뒤 규칙이 이긴다) */
QFrame#Sidebar{background:@webSide;border:0;border-right:1px solid @border;border-radius:0;}
QFrame#Sidebar QLabel#Brand,QFrame#Sidebar QLabel#LogoMark{font-size:18px;font-weight:700;}
QLabel#Beta{color:@muted;font-size:11px;}
QPushButton#NewChat{background:@accent;border:0;border-radius:14px;color:#ffffff;font-size:15px;font-weight:600;text-align:left;padding:0 16px;}
QPushButton#NewChat:hover{background:@accentHover;}
QPushButton#Nav{background:transparent;border:0;border-radius:12px;color:@muted;font-size:14px;font-weight:500;text-align:left;padding:0 12px;}
QPushButton#Nav:hover{background:@tn;color:@text;}
QPushButton#Nav:checked{background:@tn;color:@text;}
QPushButton#Nav:disabled{background:transparent;color:@muted;}
QListWidget#History{background:transparent;border:0;outline:0;font-size:14px;}
QListWidget#History::item{border-radius:12px;padding:9px 12px;color:@text;}
QListWidget#History::item:hover,QListWidget#History::item:selected{background:@tn;}
QFrame#Composer{background:@sf;border:0;border-radius:28px;}
QFrame#Composer QPlainTextEdit{background:transparent;border:0;font-size:15px;}
QFrame#Composer QPushButton#Attach{background:@tn;border:0;border-radius:18px;min-width:38px;max-width:38px;min-height:38px;max-height:38px;padding:0;font-size:22px;font-weight:400;}
QFrame#Composer QPushButton#Attach:hover{background:@tn2;}
QFrame#Composer QPushButton#Send{border-radius:18px;min-width:38px;max-width:38px;min-height:38px;max-height:38px;padding:0;font-size:18px;}
QPushButton#Example{background:@sf;border:0;border-radius:18px;min-height:37px;padding:0 16px;font-size:14px;font-weight:400;color:@text;}
QPushButton#Example:hover{background:@hv9;}
QLabel#Title{font-size:26px;font-weight:650;}
QComboBox#ModelSelector{font-size:15px;font-weight:600;}
QMenu{background:@surface;border:1px solid @border;border-radius:14px;padding:6px;}
QMenu::item{padding:9px 24px;border-radius:10px;}
QMenu::item:selected{background:@tn;}
QPushButton#Chip{border-radius:16px;min-height:22px;padding:5px 14px;}
QFrame#Composer QPushButton#Chip{border-radius:14px;min-height:28px;max-height:28px;padding:0 14px;}
QWidget#Overlay{background:rgba(0,0,0,0.45);}
QFrame#Dialog,QFrame#SettingsDialog{background:@surface;border:1px solid @border;border-radius:16px;}
QFrame#DialogHead{background:transparent;border:0;border-bottom:1px solid @border;border-radius:0;}
QLabel#DialogTitle{font-size:15px;font-weight:700;}
QPushButton#Close{background:transparent;border:0;border-radius:16px;min-width:32px;min-height:32px;padding:0;color:@muted;font-size:15px;}
QPushButton#Close:hover{background:@tn;color:@text;}
QFrame#SettingsRail{background:transparent;border:0;border-right:1px solid @border;border-radius:0;}
QFrame#SettingsRail QLineEdit{background:@tn;border:0;border-radius:10px;min-height:32px;padding:0 10px;font-size:13px;}
QPushButton#SettingsNav{border-radius:9px;text-align:left;padding:0 10px;font-size:13px;font-weight:500;color:@text;}
QFrame#SettingsDialog QPushButton{min-height:30px;max-height:32px;padding:5px 11px;border-radius:9px;font-size:13px;}
QFrame#SettingsDialog QPushButton#SettingsNav{min-height:32px;max-height:32px;padding:0 10px;}
QFrame#SettingsDialog QPushButton#Close{min-width:30px;max-width:30px;min-height:30px;max-height:30px;padding:0;border-radius:15px;}
QFrame#SettingsDialog QPushButton#Primary{padding:5px 14px;border-radius:9px;}
QLabel#InfoHint{color:@muted;font-size:14px;font-weight:600;min-width:14px;max-width:14px;}
QLabel#InfoValue{background:@tn;border:0;border-radius:7px;padding:3px 9px;color:@text;font-size:12px;font-weight:600;}
QPushButton#SettingsNav:checked{background:@accSoft2;color:@accent;font-weight:500;}
QFrame#Dialog QStackedWidget,QFrame#Dialog QStackedWidget > QWidget,QFrame#SettingsDialog QStackedWidget,QFrame#SettingsDialog QStackedWidget > QWidget{background:transparent;}
QFrame#Flat{background:transparent;border:0;border-radius:0;}
QFrame#Flat QLabel{font-size:14px;}
QFrame#Flat QLabel#CardTitle{font-weight:700;}
QFrame#Flat QLabel#Muted{font-size:12px;}
QLabel#H2{font-size:22px;font-weight:700;}
QFrame#Toggle{background:@tn6;border:0;border-radius:12px;}
QFrame#Toggle QPushButton#ViewToggle{background:transparent;border:0;border-radius:9px;min-width:34px;max-width:34px;min-height:32px;max-height:32px;padding:0;font-size:15px;}
QFrame#Toggle QPushButton#ViewToggle:checked{background:@hv9;color:@text;}
QLineEdit#Search{background:@surface;border:1px solid @border;border-radius:12px;padding:0 14px;font-size:14px;}
QPushButton#Tab{background:transparent;border:0;border-radius:17px;min-height:34px;max-height:34px;padding:0 14px;font-size:14px;color:@muted;}
QPushButton#Tab:hover{color:@text;}
QPushButton#Tab:checked{background:@hv9;color:@text;font-weight:600;}
QLabel#EmptyState{color:@muted;font-size:14px;}
QLabel#Count{color:@muted;font-size:14px;}
QPushButton#Add{background:transparent;border:1px solid @border;border-radius:10px;min-height:30px;max-height:30px;padding:0 14px;font-size:13px;font-weight:600;color:@text;}
QPushButton#Add:hover{background:@tn;}
QLabel#Section{color:@muted;font-size:12px;font-weight:600;padding-top:4px;}
QFrame#ModelCard{background:@surface;border:1px solid @border;border-radius:16px;padding:0;}
QFrame#ModelCard:hover{border:1px solid @muted;}
QFrame#ModelCard QLabel#CardTitle{font-size:15px;font-weight:700;}
QFrame#ModelCard QLabel#Muted{font-size:12px;}
QFrame#ModelCard QLabel#Desc{font-size:13px;}
QFrame#ModelCard QLabel#Tag{background:@tn;color:@muted;border-radius:9px;min-height:18px;max-height:18px;padding:0 8px;font-size:11px;}
QPushButton#Copy{background:transparent;border:0;border-radius:8px;min-width:28px;max-width:28px;min-height:28px;max-height:28px;padding:0;}
QPushButton#Copy:hover{background:@tn;}
QLabel#Message{font-family:'Pretendard';font-size:15px;}
QPushButton#ConnectorKind{border:0;background:transparent;color:@muted;border-radius:17px;padding:7px 14px;font-size:14px;min-height:20px;}
QPushButton#ConnectorKind:hover{color:@text;}
QPushButton#ConnectorKind:checked{background:@surface2;color:@text;font-weight:600;}
QPushButton#ConnectorSection{border:0;background:transparent;color:@muted;border-radius:7px;padding:4px 14px;min-height:18px;}
QPushButton#ConnectorSection:checked{background:@surface2;color:@text;font-weight:600;}
QLineEdit#ConnectorSearch{background:@surface;border:1px solid @border;border-radius:8px;padding:0 12px;font-size:13px;}
QLineEdit#ConnectorSearch:focus{border-color:@accent;}
QPushButton#ConnectorRow{background:transparent;border:0;border-radius:16px;text-align:left;}
QPushButton#ConnectorRow:hover:enabled{background:@surface2;}
QPushButton#ConnectorRow QLabel{background:transparent;}
QPushButton#ConnectorRow QLabel#ConnectorIcon{background:@surface;}
QLabel#ConnectorName{font-size:15px;font-weight:600;color:@text;}
QLabel#ConnectorOff{font-size:15px;font-weight:600;color:@muted;}
QLabel#ConnectorAbout{font-size:13px;color:@muted;}
QLabel#ConnectorPlus{font-size:18px;color:@muted;}
QPushButton#ConnectorRow QLabel#ConnectorSoon{background:@surface2;border-radius:10px;font-size:11px;color:@muted;}
QLabel#ConnectorGroup{font-size:12px;font-weight:600;color:@muted;margin:12px 2px 4px 2px;}
QLabel#ConnectorIcon{background:@surface;border:1px solid @border;}
QFrame#CodeBlock{background:@surface;border:1px solid @border;border-radius:14px;}
QFrame#CodeHead{background:transparent;border:0;border-bottom:1px solid @border;}
QFrame#CodeBlock QPlainTextEdit{background:transparent;border:0;border-radius:0;padding:4px 10px 0 10px;font-family:Consolas,monospace;font-size:13px;}
QFrame#CodeBlock QScrollBar:horizontal{height:8px;background:transparent;margin:0 8px;}
QFrame#CodeBlock QScrollBar::handle:horizontal{background:@border;border-radius:4px;min-width:30px;}
QFrame#CodeBlock QScrollBar::add-line,QFrame#CodeBlock QScrollBar::sub-line,QFrame#CodeBlock QScrollBar::add-page,QFrame#CodeBlock QScrollBar::sub-page{width:0;background:transparent;}
QFrame#ArtifactPanel QPushButton#Chip{padding:4px 10px;min-width:0;}
QPushButton#CodeAction{background:transparent;border:0;border-radius:6px;padding:3px 9px;color:@muted;font-size:12px;}
QPushButton#CodeAction:hover{background:@hover;color:@text;}
QFrame#ArtifactPanel{background:@surface;border:1px solid @border;border-radius:18px;}
QFrame#ArtifactPanel QPlainTextEdit{background:@bg;border:0;border-radius:12px;font-family:Consolas,monospace;font-size:13px;padding:10px;}
QLabel#Time{color:@muted;font-size:12px;padding:0 4px;}
QFrame#PlusMenu{background:@bg;border:1px solid @border;border-radius:16px;}
QPushButton#PlusItem{background:transparent;border:0;border-radius:10px;min-height:44px;padding:0;}
QPushButton#PlusItem:hover{background:@hv9;}
QPushButton#PlusItem QLabel{background:transparent;}
QPushButton#PlusItem QLabel#PlusTitle{font-size:14px;font-weight:600;}
QPushButton#PlusItem QLabel#PlusSub{font-size:12px;color:@muted;}
QLabel#LibraryTitle{font-size:16.5pt;font-weight:700;}
QLabel#LibrarySubtitle{color:@muted;font-size:9.75pt;}
QLabel#NavSoonTag{background:@tn;border:0;border-radius:8px;padding:2px 7px;color:@muted;font-size:8pt;font-weight:500;}
QPushButton#More{background:@surface;border:0;border-radius:8px;padding:0;color:@muted;font-size:15px;}
QPushButton#More:hover{color:@text;}
QFrame#Line{background:@border;border:0;min-height:1px;max-height:1px;}
QFrame#Flat QComboBox{background:transparent;border:0;border-radius:10px;padding:6px 26px 6px 10px;font-size:14px;}
QFrame#Flat QComboBox:hover{background:@tn;}
QFrame#Flat QPushButton{min-height:30px;border-radius:10px;font-size:13px;}
/* END WEB-AGENT */
"""


def build_qss(theme: str, arrow_url: str) -> str:
    colors = dict(PALETTES.get(theme, PALETTES["dark"]), arrow=arrow_url)

    def rgb(color: str) -> tuple[int, int, int]:
        color = color.lstrip("#")
        return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)

    def over(top: str, base: str, alpha: float) -> str:
        t, b = rgb(top), rgb(base)
        return "#%02x%02x%02x" % tuple(round(t[i] * alpha + b[i] * (1 - alpha)) for i in range(3))

    def rgba(color: str, alpha: float) -> str:
        r, g, b = rgb(color)
        return f"rgba({r},{g},{b},{alpha})"

    # 웹 버전 '일반 모드' 표면 값: 글자색을 배경 위에 5/7/8/9/14% 올린 색
    text, bg = colors["text"], colors["bg"]
    colors.update(
        sf=over(text, bg, 0.05), tn=over(text, bg, 0.08), tn6=over(text, bg, 0.06), tn2=over(text, bg, 0.14), fi=over(text, bg, 0.07),
        hv9=over(text, bg, 0.09), recbg=over(colors["accent"], bg, 0.09), recbg2=over(colors["accent"], bg, 0.14),
        focus=rgba(colors["accent"], 0.5),
        okSoft=over(colors["ok"], bg, 0.14), warnSoft=over(colors["warn"], bg, 0.15),
        badSoft=over(colors["danger"], bg, 0.14), accSoft2=over(colors["accent"], bg, 0.14),
    )
    colors["webSide"] = over(text, bg, 0.03)
    css = QSS_TEMPLATE
    for key in sorted(colors, key=len, reverse=True):
        css = css.replace("@" + key, colors[key])
    return css


# 웹 style.css 의 --ic 아이콘 path 그대로 (이미지 생성은 웹에 메뉴가 없어 같은 선 규격으로 그림)
NAV_ICONS = {
    "image": '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="M21 16l-5-5-9 9"/>',
    "library": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "models": '<path d="M21 8l-9-5-9 5v8l9 5 9-5z"/><path d="M3.3 7.5L12 12.5l8.7-5M12 22V12.5"/>',
    "connector": '<path d="M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0zM12 18v4"/>',
    "look": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M19 5l-1.5 1.5M6.5 17.5L5 19"/>',
    "data": '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    "edit": '<path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
    "regen": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5"/>',
    "file": '<path d="M21 11l-9 9a5 5 0 0 1-7-7l9-9a3.5 3.5 0 0 1 5 5l-9 9a2 2 0 0 1-3-3l8-8"/>',
    "screen": '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8M12 17v4"/>',
    "agent": '<path d="M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2z"/>',
    "logo": '<path d="M12 3v18M3 12h18M5.6 5.6l12.8 12.8M18.4 5.6L5.6 18.4"/>',
    "copy": '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',
    "update": '<path d="M12 4v11M7 11l5 5 5-5M5 20h14"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
    "settings": '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
}


def nav_icon(key: str, color: str) -> QIcon:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{NAV_ICONS[key]}</svg>')
    pixmap = QPixmap(36, 36)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    return QIcon(pixmap)


def make_arrow_icon(theme: str) -> str:
    folder = DATA / "cache" / "ui"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"chevron-{theme}.png"
    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(PALETTES[theme]["muted"]), 2.4, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawPolyline([QPointF(6, 9), QPointF(12, 15), QPointF(18, 9)])
    painter.end()
    pixmap.save(str(path), "PNG")
    return path.as_posix()


def breakable(text: str) -> str:
    """공백 없이 긴 문자열도 줄바꿈되게 끊을 자리를 넣는다."""
    return re.sub(r"\S{40,}", lambda m: "\u200b".join(m[0][i:i + 24] for i in range(0, len(m[0]), 24)), text)


def save_code(parent, language: str, code: str) -> None:
    extension_map = {"javascript": "js", "typescript": "ts", "python": "py", "markdown": "md",
                     "html": "html", "htm": "html", "svg": "svg", "bash": "sh", "shell": "sh"}
    extension = extension_map.get(language, language if re.fullmatch(r"[a-z0-9]{1,5}", language) else "txt")
    path, _ = QFileDialog.getSaveFileName(parent, "코드 저장", f"code.{extension}", "모든 파일 (*)")
    if path:
        try:
            Path(path).write_text(code, encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(parent, "저장 실패", str(exc))


class CodeView(QPlainTextEdit):
    """코드는 줄바꿈 없이 블록 안에서만 스크롤한다. 세로로 넘치지 않으면 휠은 대화창에 넘긴다."""
    def wheelEvent(self, event) -> None:
        delta = event.angleDelta()
        if abs(delta.y()) > abs(delta.x()) and not self.verticalScrollBar().maximum():
            event.ignore()
            return
        super().wheelEvent(event)


class CodeBlock(QFrame):
    def __init__(self, language: str, code: str):
        super().__init__()
        self.setObjectName("CodeBlock")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 6)
        outer.setSpacing(0)
        head = QFrame()
        head.setObjectName("CodeHead")
        row = QHBoxLayout(head)
        row.setContentsMargins(14, 4, 8, 4)
        row.setSpacing(2)
        self.name = QLabel()
        self.name.setObjectName("Muted")
        row.addWidget(self.name, 1)
        self.preview = self.action("미리보기", self.open_preview)
        self.save = self.action("저장", lambda: save_code(self, self.language, self.code))
        self.copy = self.action("복사", self.copy_code)
        for button in (self.preview, self.save, self.copy):
            row.addWidget(button)
        outer.addWidget(head)
        self.view = CodeView()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.setMinimumWidth(1)
        outer.addWidget(self.view)
        self.code = None
        self.update_code(language, code)

    def action(self, title: str, run) -> QPushButton:
        button = QPushButton(title)
        button.setObjectName("CodeAction")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda checked=False: run())
        return button

    def update_code(self, language: str, code: str) -> None:
        if code == self.code and language == self.language:
            return
        self.language, self.code = language, code
        self.name.setText(language or "코드")
        self.preview.setVisible(language in {"html", "htm", "svg"} or (
            not language and bool(re.match(r"\s*(<!doctype html|<html|<svg)", code, re.I))))
        self.view.setPlainText(code)
        self.view.ensurePolished()
        font = QFont("Consolas")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPixelSize(13)
        lines = code.count("\n") + 1
        self.view.setFixedHeight(min(380, lines * (QFontMetrics(font).lineSpacing() + 1) + 34))

    def copy_code(self) -> None:
        QApplication.clipboard().setText(self.code)
        self.copy.setText("복사됨")
        QTimer.singleShot(1500, self.copy, lambda: self.copy.setText("복사"))

    def open_preview(self) -> None:
        host = self.window()
        if hasattr(host, "show_artifact_preview"):
            host.show_artifact_preview(self.language, self.code, "preview")


class RichMessageLabel(QWidget):
    """마크다운 본문. 글은 QLabel, 코드 블록은 따로 스크롤되는 CodeBlock 으로 그린다."""
    def __init__(self, text: str = "", parent=None, on_accent: bool = False):
        super().__init__(parent)
        self.on_accent = on_accent
        self.raw_text = ""
        self.flags = Qt.TextInteractionFlag.TextBrowserInteraction
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(10)
        self.parts: list[QWidget] = []
        self.setText(text)

    def setTextInteractionFlags(self, flags) -> None:
        self.flags = flags

    def setText(self, text: str) -> None:
        self.raw_text = str(text or "")
        if self.on_accent:  # 내가 쓴 글은 마크다운으로 해석하지 않고 그대로 보여 준다
            self.show_parts([("plain", "", breakable(self.raw_text))])
            return
        parser = MarkdownIt("gfm-like", {"html": False, "linkify": True, "breaks": True})
        tasklists_plugin(parser)
        parser.renderer.rules["text"] = lambda tokens, idx, *_: html.escape(breakable(tokens[idx].content))
        parser.renderer.rules["code_inline"] = lambda tokens, idx, *_: (
            f"<code>{html.escape(breakable(tokens[idx].content))}</code>")
        parser.renderer.rules["fence"] = lambda tokens, idx, *_: (
            f'<pre style="white-space:pre-wrap;">{html.escape(breakable(tokens[idx].content))}</pre>')
        env: dict = {}
        segments, pending = [], []

        def flush() -> None:
            if pending:
                segments.append(("html", "", parser.renderer.render(list(pending), parser.options, env)))
                pending.clear()

        for token in parser.parse(self.raw_text, env):
            if token.type == "fence" and token.level == 0:
                flush()
                info = (token.info or "").strip().split()
                segments.append(("code", info[0].lower() if info else "", token.content.rstrip("\n")))
            else:
                pending.append(token)
        flush()
        self.show_parts(segments)

    def show_parts(self, segments) -> None:
        """스트리밍 중에도 깜빡이지 않게 같은 종류의 조각은 다시 만들지 않는다."""
        for index, (kind, language, content) in enumerate(segments):
            part = self.parts[index] if index < len(self.parts) else None
            if part is None or part.property("kind") != kind:
                while len(self.parts) > index:
                    old = self.parts.pop()
                    old.hide()
                    old.deleteLater()
                part = CodeBlock(language, content) if kind == "code" else self.text_label(kind)
                part.setProperty("kind", kind)
                self.parts.append(part)
                self.body.addWidget(part)
            if kind == "code":
                part.update_code(language, content)
            elif kind == "html":
                part.setText(self.styled(content))
            else:
                part.setText(content)
        while len(self.parts) > len(segments):
            old = self.parts.pop()
            old.hide()
            old.deleteLater()

    def text_label(self, kind: str) -> QLabel:
        label = QLabel()
        label.setObjectName("Message")
        label.setWordWrap(True)
        label.setMinimumWidth(1)  # 긴 내용이 대화 영역 전체를 넓히지 않게
        label.setTextFormat(Qt.TextFormat.PlainText if kind == "plain" else Qt.TextFormat.RichText)
        label.setTextInteractionFlags(self.flags)
        label.linkActivated.connect(lambda url: QDesktopServices.openUrl(QUrl(url))
                                    if QUrl(url).scheme().lower() in {"http", "https", "mailto"} else None)
        return label

    def styled(self, rendered: str) -> str:
        light = QColor(self.palette().color(QPalette.ColorRole.Text)).lightness() <= 128
        c = PALETTES["light" if light else "dark"]
        rendered = (rendered
                    .replace("<table>", f'<table width="100%" border="1" cellspacing="0" cellpadding="8" '
                             f'style="border-collapse:collapse;border-style:solid;border-color:{c["border"]};margin-bottom:10px;">')
                    .replace("<th>", f'<th align="left" bgcolor="{c["surface2"]}">')
                    .replace('<th style="', f'<th bgcolor="{c["surface2"]}" style="')
                    .replace("<blockquote>", f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-bottom:10px;">'
                             f'<tr><td width="3" bgcolor="{c["accent"]}"></td><td bgcolor="{c["surface"]}" '
                             f'style="padding:8px 14px 0 14px;color:{c["muted"]};">')
                    .replace("</blockquote>", "</td></tr></table>"))
        stylesheet = f"""
        p {{ margin:0 0 10px 0; line-height:150%; }}
        h1,h2,h3,h4,h5,h6 {{ margin:16px 0 8px 0; font-weight:650; }}
        h1 {{ font-size:x-large; }} h2 {{ font-size:large; }} h3,h4 {{ font-size:medium; }}
        ul,ol {{ margin-top:0; margin-bottom:10px; }}
        li {{ margin:4px 0; line-height:145%; }}
        a {{ color:{c["accent"]}; }}
        code {{ background-color:{c["surface2"]}; font-family:Consolas,monospace; }}
        pre {{ background-color:{c["surface"]}; font-family:Consolas,monospace; }}
        """
        rendered = rendered.strip()
        if rendered.endswith("</p>"):  # 마지막 문단 아래 빈 여백 제거
            head, _, tail = rendered.rpartition("<p>")
            rendered = f'{head}<p style="margin-bottom:0;">{tail}'
        return f"<style>{stylesheet}</style><div>{rendered}</div>"


class FadingHistoryDelegate(QStyledItemDelegate):
    """긴 대화 제목의 끝부분을 자연스럽게 페이드아웃한다."""
    def paint(self, painter: QPainter, option, index) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        title = opt.text
        opt.text = ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        if not title:
            return
        rect = opt.rect.adjusted(10, 0, -10, 0)
        color = opt.palette.color(
            QPalette.ColorRole.HighlightedText
            if opt.state & QStyle.StateFlag.State_Selected
            else QPalette.ColorRole.Text
        )
        gradient = QLinearGradient(rect.left(), 0, rect.right(), 0)
        faded = QColor(color)
        faded.setAlpha(0)
        gradient.setColorAt(0.0, color)
        gradient.setColorAt(0.76, color)
        gradient.setColorAt(1.0, faded)
        painter.save()
        painter.setClipRect(rect)
        painter.setPen(QPen(QBrush(gradient), 1))
        painter.drawText(
            rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            title,
        )
        painter.restore()



class StatusPill(QLabel):
    """상태 문구 앞의 ●/○ 를 색 점으로 바꿔 보여주는 알약 라벨."""

    def __init__(self, text: str = ""):
        super().__init__()
        self.setObjectName("Pill")
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setMaximumWidth(460)
        self.setText(text)

    def setText(self, text: str) -> None:
        plain = text.strip()
        dot = ""
        if plain[:1] in ("●", "○"):
            ok = plain[0] == "●"
            bad = "실패" in plain or "오류" in plain
            color = "#4cc17f" if ok else ("#ef6b5b" if bad else "#9099a8")
            dot = f'<span style="color:{color}">●</span>&nbsp;&nbsp;'
            plain = plain[1:].strip()
        super().setText(dot + html.escape(plain))
        self.setToolTip(plain)
        idle = text.strip()[:1] == "○" and re.match(r"○\s*(모델 미선택|모델 미설치|모델 \d+개 준비됨)", text.strip())
        self.setVisible(not idle)

def _colorref(hex_color: str) -> int:
    value = hex_color.lstrip("#")
    red, green, blue = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    return red | (green << 8) | (blue << 16)


def style_title_bar(window: QWidget, theme: str) -> None:
    """Windows에서 제목 표시줄을 앱 색에 맞춘다(10: 다크/라이트만, 11: 배경·글자·테두리색까지). 다른 OS에서는 무시."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        colors = PALETTES[theme]
        hwnd = int(window.winId())
        dwm = ctypes.windll.dwmapi

        def set_attr(attribute: int, value: int) -> int:
            data = ctypes.c_int(value)
            return dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(data), ctypes.sizeof(data))

        dark = 1 if theme == "dark" else 0
        if set_attr(20, dark) != 0:
            set_attr(19, dark)
        set_attr(35, _colorref(colors["bg"]))
        set_attr(36, _colorref(colors["text"]))
        set_attr(34, _colorref(colors["border"]))
    except Exception:
        pass


def make_app_icon(theme: str) -> QIcon:
    # 테마와 상관없이 항상 같은 브랜드 아이콘(파란 배경 + 흰 ✳). 그림은 app_icon.py 에 있다.
    return make_brand_icon()


# 웹 app.js 의 예시 칩(EXS). 기기 확인 도구는 데스크톱에 없어 뺐다.
EXAMPLE_PROMPTS = (
    ("🎨 이미지 그리기", "귀여운 아기 여우가 숲에 있는 그림을 그려줘"),
    ("🌐 웹페이지 만들기", "간단한 계산기 웹페이지를 만들어줘"),
    ("✍️ 글 다듬기", "내가 쓴 글을 자연스럽게 다듬어줘:\n"),
)


# 추천 모델 카드. 파일은 해당 저장소에서 quant 이름이 들어간 GGUF를 골라 받는다. gb 는 대략적인 파일 크기.
MODEL_CATALOG = (
    {"name": "Qwen3 0.6B", "repo": "unsloth/Qwen3-0.6B-GGUF", "quant": "Q4_K_M", "key": "qwen306b", "gb": 0.4,
     "lang": "다국어(한국어 보통)", "desc": "저사양용. 가볍고 빠른 기본 모델"},
    {"name": "Gemma 3 1B IT", "repo": "ggml-org/gemma-3-1b-it-GGUF", "quant": "Q4_K_M", "key": "gemma31bit", "gb": 0.8,
     "lang": "다국어(한국어 양호)", "desc": "구글 소형 모델. 일반 사양의 한국어 대화용"},
    {"name": "Qwen3 1.7B", "repo": "unsloth/Qwen3-1.7B-GGUF", "quant": "Q4_K_M", "key": "qwen317b", "gb": 1.1,
     "lang": "다국어(한국어 보통)", "desc": "중간 사양용. 속도와 품질의 균형"},
    {"name": "Qwen3 4B", "repo": "unsloth/Qwen3-4B-GGUF", "quant": "Q4_K_M", "key": "qwen34b", "gb": 2.5,
     "lang": "다국어(한국어 양호)", "desc": "고성능 PC용. 검증된 큰 모델"},
    {"name": "Gemma 3 4B IT", "repo": "ggml-org/gemma-3-4b-it-GGUF", "quant": "Q4_K_M", "key": "gemma34bit", "gb": 2.5,
     "lang": "다국어(한국어 우수)", "desc": "이미지 입력도 가능한 모델. 이미지는 mmproj 파일을 직접 받기에서 함께 받아야 해요"},
    {"name": "Qwen3 8B", "repo": "unsloth/Qwen3-8B-GGUF", "quant": "Q4_K_M", "key": "qwen38b", "gb": 5.0,
     "lang": "다국어(한국어 우수)", "desc": "여유 있는 GPU/RAM용. 답변 품질이 높아요"},
    {"name": "Gemma 3 12B IT", "repo": "ggml-org/gemma-3-12b-it-GGUF", "quant": "Q4_K_M", "key": "gemma312bit", "gb": 7.3,
     "lang": "다국어(한국어 우수)", "desc": "고사양용 큰 모델. 메모리를 많이 써요"},
)


class ModelCard(QFrame):
    """클릭할 수 있는 모델 카드."""

    def __init__(self, on_click):
        super().__init__()
        self.setObjectName("ModelCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._on_click = on_click

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_click()
        super().mousePressEvent(event)


def make_tag(text: str, kind: str = "") -> QLabel:
    tag = QLabel(text)
    tag.setObjectName("Tag")
    tag.setProperty("kind", kind)
    return tag


ATTACH_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
ATTACH_TEXT_LIMIT = 30000


def import_text_file(path: str) -> Path:
    """글자로 읽을 수 있는 파일만 앱 첨부 폴더로 복사한다. 내용은 대화에 글로 함께 전달된다."""
    source = Path(path)
    if source.stat().st_size > 1024 * 1024:
        raise RuntimeError("텍스트 파일은 1MB 이하만 첨부할 수 있습니다.")
    head = source.read_bytes()[:4096]
    if b"\x00" in head:
        raise RuntimeError("글자로 읽을 수 없는 파일입니다. (이미지는 png/jpg/webp/bmp, 그 외는 텍스트·코드 파일을 지원해요)")
    folder = DATA / "attachments"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{int(time.time() * 1000) % 10**8:08d}-{re.sub(r'[^\w.\-가-힣]+', '_', source.name)}"
    shutil.copyfile(source, target)
    return target


def attachment_text(path: Path) -> str:
    raw = path.read_bytes().decode("utf-8", errors="replace")
    clipped = raw[:ATTACH_TEXT_LIMIT] + ("\n…(길어서 여기까지만 전달됨)" if len(raw) > ATTACH_TEXT_LIMIT else "")
    return f"[첨부 파일: {path.name.split('-', 1)[-1]}]\n```\n{clipped}\n```"


def import_chats(db: sqlite3.Connection, path: Path) -> int:
    """백업의 대화를 지금 대화에 더한다. 이미 있는 대화(제목·만든 시각이 같음)는 건너뛴다."""
    added = 0
    with contextlib.closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        source.row_factory = sqlite3.Row

        def insert(table: str, row: sqlite3.Row, **changes) -> int:
            known = {column[1] for column in db.execute(f"PRAGMA table_info({table})")}
            values = {key: row[key] for key in row.keys() if key in known and key != "id"} | changes
            marks = ",".join("?" * len(values))
            return db.execute(f"INSERT INTO {table}({','.join(values)}) VALUES({marks})",
                              list(values.values())).lastrowid

        with db:  # 중간에 실패하면 아무것도 넣지 않는다
            for chat in source.execute("SELECT * FROM chats ORDER BY id"):
                if db.execute("SELECT 1 FROM chats WHERE title=? AND created=?",
                              (chat["title"], chat["created"])).fetchone():
                    continue
                chat_id = insert("chats", chat)
                for message in source.execute("SELECT * FROM messages WHERE chat_id=? ORDER BY id", (chat["id"],)):
                    message_id = insert("messages", message, chat_id=chat_id)
                    for item in source.execute("SELECT * FROM message_attachments WHERE message_id=?", (message["id"],)):
                        insert("message_attachments", item, message_id=message_id)
                added += 1
    return added


def connect_db() -> sqlite3.Connection:
    db = sqlite3.connect(DATA / "studio.sqlite3", check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA journal_mode=DELETE")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS chats(
            id INTEGER PRIMARY KEY, title TEXT NOT NULL,
            model TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY,
            chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            role TEXT NOT NULL, content TEXT NOT NULL, created REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS ix_messages_chat ON messages(chat_id,id);
        CREATE TABLE IF NOT EXISTS message_attachments(
            id INTEGER PRIMARY KEY,
            message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
            file_path TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
    """)
    db.commit()
    columns = {row["name"] for row in db.execute("PRAGMA table_info(chats)")}
    if "timeline" not in {row["name"] for row in db.execute("PRAGMA table_info(messages)")}:
        db.execute("ALTER TABLE messages ADD COLUMN timeline TEXT NOT NULL DEFAULT ''")
    if "pin" not in columns:
        db.execute("ALTER TABLE chats ADD COLUMN pin INTEGER NOT NULL DEFAULT 0")
    if "folder" not in columns:
        db.execute("ALTER TABLE chats ADD COLUMN folder TEXT NOT NULL DEFAULT ''")
    db.commit()
    return db


SECRET_SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M5 21V11a7 7 0 0114 0v10l-2.5-2-2.3 2-2.2-2-2.2 2-2.3-2z"/><circle cx="9.5" cy="11" r=".6" fill="currentColor"/><circle cx="14.5" cy="11" r=".6" fill="currentColor"/></svg>'


TASK_ICONS = {
    "terminal_run": '<path d="M4 6l5 6-5 6M12 18h8"/>',
    "image_generate": '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M4 18l5-5 4 4 3-3 4 4"/>',
    "workspace_search": '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>',
    "memory": '<path d="M6 4h12v16l-6-4-6 4z"/>',
    "file": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5"/>',
    "done": '<circle cx="12" cy="12" r="9"/><path d="M8 12l3 3 5-6"/>',
    "fail": '<circle cx="12" cy="12" r="9"/><path d="M12 7v6M12 16.5v.5"/>',
}


class SpinStar(QWidget):
    """돌면서 커졌다 작아지는 별. 태스크가 진행 중임을 알려 준다."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(22, 22)
        self.clock = QElapsedTimer()
        self.clock.start()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)
        self.timer.start(30)

    def paintEvent(self, event) -> None:
        seconds = self.clock.elapsed() / 1000
        phase = (seconds % 1.6) / 1.6
        eased = phase * phase * (3 - 2 * phase)
        size = 7.5 + 2.5 * math.sin(phase * math.pi)
        path = QPainterPath(QPointF(0, -size))
        for x, y in ((size, 0), (0, size), (-size, 0), (0, -size)):
            path.quadTo(QPointF(0, 0), QPointF(x, y))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        painter.rotate(eased * 180)
        painter.fillPath(path, QColor(PALETTES["dark"]["accent"]))


# 웹 버전(local-ai-studio/app.js)의 커넥터 목록. (아이콘, 이름, 분류, 설명, 열 페이지, 데이터 전송, 사용 설명)
CONNECTOR_KINDS = ["모두", "연결됨", "만들기", "도구", "생활"]
CONNECTORS = [
    ("🎵", "AI 작곡기", "만들기", "한 줄 설명만 쓰면 AI가 곡을 만들어 줘요", "ai-composer.html", "", ""),
    ("🎬", "AI 영상 제작기", "만들기", "AI가 준 JSON으로 영상을 미리보고 MP4로 저장해요", "ai-video-maker.html", "", ""),
    ("📝", "마이프롬프트", "만들기", "직접 만든 AI 프롬프트를 모아둔 라이브러리예요", "my-prompts.html", "", ""),
    ("🔍", "Device Inspector+", "도구", "CPU · GPU · 디스크 · 배터리 · 실행 중인 프로그램까지 AI가 확인해 줘요", "", "없음",
     "기기 사양이나 상태를 물을 때 AI가 확인한 뒤 답해요."),
    ("🌐", "웹 검색", "도구", "최신 정보를 인터넷에서 찾아 답해 줘요", "", "Tavily 서버 · 검색할 때 검색어를 보내요",
     "최신 소식이나 모르는 내용을 물으면 AI가 검색해서 답해요."),
    ("⛅", "날씨", "생활", "지역을 말하면 지금 날씨와 7일 예보를 확인해 줘요", "",
     "Open-Meteo 서버 · 날씨를 확인할 때 말한 지역 이름을 보내요", "\"서울 내일 비 와?\"처럼 지역을 말해 물어보세요."),
    ("🎧", "트랙리스트", "도구", "영상 타임테이블을 곡 단위로 나눠 재생해요", "tracklist.html", "", ""),
    ("🌤️", "오늘의 조각들", "생활", "날씨 · 일출몰 · 미세먼지를 카드로 모아봐요", "todaycard.html", "", ""),
]


class ElideLabel(QLabel):
    """좁으면 끝을 … 로 줄인다. 웹 목록과 같은 모양."""
    def __init__(self, value: str, name: str):
        super().__init__(value)
        self.full = value
        self.setObjectName(name)
        self.setMinimumWidth(1)

    def resizeEvent(self, event) -> None:
        self.setText(self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, self.width()))
        super().resizeEvent(event)


class ConnectorsPage(QWidget):
    """커넥터 화면. 도구가 있는 커넥터는 연결할 수 있고, 나머지와 MCP 는 준비 중이다."""
    def __init__(self, column_for, window):
        super().__init__()
        self.setObjectName("Page")
        root = column_for(self)
        root.setSpacing(0)
        header = QHBoxLayout()
        header.setContentsMargins(0, 6, 0, 10)
        title = QLabel("커넥터")
        title.setObjectName("LibraryTitle")
        header.addWidget(title)
        header.addSpacing(14)
        self.section, self.kind, self.opened = "커넥터", "모두", None
        self.window_ = window
        self.sections = QFrame()  # 라이브러리의 보기 전환과 같은 모양
        self.sections.setObjectName("Toggle")
        self.sections.setFixedHeight(34)
        switch = QHBoxLayout(self.sections)
        switch.setContentsMargins(3, 3, 3, 3)
        switch.setSpacing(2)
        group = QButtonGroup(self.sections)
        for name in ("커넥터", "MCP"):
            button = QPushButton(name)
            button.setObjectName("ConnectorSection")
            button.setCheckable(True)
            button.setChecked(name == self.section)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False, value=name: self.set_section(value))
            group.addButton(button)
            switch.addWidget(button)
        header.addWidget(self.sections)
        header.addStretch(1)
        self.count = QLabel("연결된 커넥터 없음")
        self.count.setObjectName("Muted")
        header.addWidget(self.count)
        header.addSpacing(10)
        self.search = QLineEdit()
        self.search.setObjectName("ConnectorSearch")
        self.search.setPlaceholderText("커넥터 검색")
        self.search.setFixedSize(220, 34)
        self.search.textChanged.connect(lambda _: self.draw())
        header.addWidget(self.search)
        root.addLayout(header)
        self.kinds = self.tags(root, CONNECTOR_KINDS, "ConnectorKind", self.set_kind)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        root.addWidget(self.scroll, 1)
        self.draw()

    def tags(self, root, names, object_name, run) -> QWidget:
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 2, 0, 10)
        row.setSpacing(4)
        group = QButtonGroup(holder)
        for name in names:
            button = QPushButton(name)
            button.setObjectName(object_name)
            button.setCheckable(True)
            button.setChecked(not group.buttons())
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False, value=name: run(value))
            group.addButton(button)
            row.addWidget(button)
        row.addStretch(1)
        root.addWidget(holder)
        return holder

    def connected(self) -> tuple[str, ...]:
        return self.window_.connected_connectors()

    def toggle_connection(self, name: str) -> None:
        names = set(self.connected()) ^ {name}
        db = self.window_.real_db
        db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", ("connectors", ",".join(sorted(names))))
        db.commit()
        self.draw()

    def set_section(self, name: str) -> None:
        self.section, self.opened = name, None
        self.draw()

    def set_kind(self, name: str) -> None:
        self.kind = name
        self.draw()

    def open(self, item) -> None:
        self.opened = item
        self.draw()

    def back(self) -> None:
        self.opened = None
        self.draw()

    @staticmethod
    def text(value: str, name: str = "", wrap: bool = False) -> QLabel:
        label = QLabel(value)
        label.setObjectName(name)
        label.setWordWrap(wrap)
        label.setMinimumWidth(1)
        return label

    def icon(self, emoji: str, size: int) -> QLabel:
        label = QLabel(emoji)
        label.setObjectName("ConnectorIcon")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setFixedSize(size, size)
        label.setStyleSheet(f"font-size:{size // 2}px;border-radius:{size // 4}px;")
        return label

    def card(self, item) -> QPushButton:
        ready = not item[4]  # 페이지만 있는 항목은 "준비 중"
        linked = item[1] in self.connected()
        card = QPushButton()
        card.setObjectName("ConnectorRow")
        card.setEnabled(ready)
        card.setFixedHeight(70)
        if ready:
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            card.clicked.connect(lambda checked=False: self.open(item))
        row = QHBoxLayout(card)
        row.setContentsMargins(12, 12, 12, 12)
        row.setSpacing(14)
        row.addWidget(self.icon(item[0], 46))
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addStretch(1)
        words.addWidget(ElideLabel(item[1], "ConnectorName" if ready else "ConnectorOff"))
        words.addWidget(ElideLabel(item[3], "ConnectorAbout"))
        words.addStretch(1)
        row.addLayout(words, 1)
        mark = self.text(("✓" if linked else "＋") if ready else "준비 중", "ConnectorPlus" if ready else "ConnectorSoon")
        mark.setMinimumWidth(0)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setFixedSize(32 if ready else 52, 32 if ready else 20)
        row.addWidget(mark)
        return card

    def draw(self) -> None:
        linked = self.connected()
        self.count.setText(f"{len(linked)}개 연결됨" if linked else "연결된 커넥터 없음")
        connectors = self.section == "커넥터"
        self.kinds.setVisible(connectors and not self.opened)
        self.sections.setVisible(not self.opened)
        self.search.setVisible(connectors and not self.opened)
        self.count.setVisible(connectors and not self.opened)
        body = QWidget()
        body.setObjectName("Page")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 24)
        layout.setSpacing(6)
        query = self.search.text().strip().lower()
        if not connectors:
            self.empty(layout, "MCP는 준비 중이에요", "MCP 서버를 추가하면 그 도구를 태스크 모드에서 쓸 수 있게 만들 예정이에요")
        elif self.opened:
            self.detail(layout, self.opened)
        elif self.kind == "연결됨" and not linked:
            self.empty(layout, "연결된 커넥터가 없어요", "커넥터를 열어 연결해 보세요")
        else:
            shown = [item for item in CONNECTORS if not query or query in " ".join(item[1:4]).lower()]
            for kind in CONNECTOR_KINDS[2:]:
                items = [item for item in shown if item[2] == kind
                         and (self.kind in ("모두", kind) or (self.kind == "연결됨" and item[1] in linked))]
                if not items:
                    continue
                layout.addWidget(self.text(kind, "ConnectorGroup"))
                grid = QGridLayout()
                grid.setHorizontalSpacing(14)
                grid.setVerticalSpacing(2)
                grid.setColumnStretch(0, 1)
                grid.setColumnStretch(1, 1)
                for index, item in enumerate(items):
                    grid.addWidget(self.card(item), index // 2, index % 2)
                layout.addLayout(grid)
            if layout.isEmpty():
                self.empty(layout, "찾는 커넥터가 없어요", "다른 이름으로 검색해 보세요")
        layout.addStretch(1)
        self.scroll.setWidget(body)  # 이전 화면은 스크롤 영역이 지운다

    def empty(self, layout, title: str, hint: str) -> None:
        layout.addSpacing(90)
        for label in (self.text(title, "Muted", True), self.text(hint, "Muted", True)):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(label)

    def detail(self, layout, item) -> None:
        emoji, name, kind, about, _, send, use = item
        back = QPushButton("← 뒤로")
        back.setObjectName("CodeAction")
        back.clicked.connect(lambda checked=False: self.back())
        layout.addWidget(back, 0, Qt.AlignmentFlag.AlignLeft)
        head = QHBoxLayout()
        head.setSpacing(16)
        head.addWidget(self.icon(emoji, 64))
        words = QVBoxLayout()
        words.addWidget(self.text(name, "LibraryTitle"))
        words.addWidget(self.text(f"Local AI Studio 제공 · {about}", "Muted", True))
        head.addLayout(words, 1)
        linked = name in self.connected()
        available = name in CONNECTOR_TOOLS
        connect = QPushButton(("연결 해제" if linked else "연결") if available else "연결 · 준비 중")
        connect.setObjectName("Chip")
        connect.setEnabled(available)
        connect.clicked.connect(lambda checked=False: self.toggle_connection(name))
        head.addWidget(connect, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(head)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(10)
        grid.setColumnMinimumWidth(0, 110)
        grid.setColumnStretch(1, 1)
        for row, (key, value) in enumerate((("카테고리", kind), ("상태", "연결됨 · 태스크 모드에서 사용" if linked else "연결 안 됨"), ("데이터 전송", send), ("사용", use))):
            grid.addWidget(self.text(key, "Muted"), row, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(self.text(value, "", True), row, 1)
        layout.addSpacing(12)
        layout.addWidget(self.text("정보", "ConnectorGroup"))
        layout.addLayout(grid)


class TaskTimeline(QWidget):
    """제미나이식 진행 타임라인: 생각은 세로선, 도구는 아이콘 줄, 끝나면 접힌다."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.steps: list[dict] = []
        self.rows: list[QWidget] = []
        self.running, self.expanded, self.title, self.frame = True, False, "", 0
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 8)
        box.setSpacing(2)
        self.head = QPushButton()
        self.head.setObjectName("TaskHead")
        self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        self.head.clicked.connect(lambda checked=False: self.toggle())
        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(6)
        self.star = SpinStar()
        head_row.addWidget(self.star)
        head_row.addWidget(self.head, 1)
        box.addLayout(head_row)
        self.body = QVBoxLayout()
        self.body.setSpacing(0)
        box.addLayout(self.body)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(420)
        self.update_head()

    def tick(self) -> None:
        self.frame += 1
        self.update_head()

    def toggle(self) -> None:
        self.expanded = not self.expanded
        self.refresh()

    def update_head(self) -> None:
        arrow = "⌄" if self.expanded else "›"
        self.star.setVisible(self.running)
        if not self.running:
            self.star.timer.stop()
        if self.running:
            self.head.setText(f"생각하는 중{'.' * (self.frame % 3 + 1)}   {arrow}")
        else:
            self.head.setText(f"{self.title}   {arrow}")

    def add(self, step: dict) -> None:
        """같은 key 의 단계는 새 줄을 만들지 않고 바꿔 그린다."""
        key = step.get("key")
        index = next((i for i, old in enumerate(self.steps) if key and old.get("key") == key), None)
        row = self.make_row(step)
        if index is None:
            self.steps.append(step)
            self.rows.append(row)
            self.body.addWidget(row)
        else:
            old, self.rows[index], self.steps[index] = self.rows[index], row, step
            self.body.insertWidget(index, row)
            old.hide()
            old.deleteLater()
        self.refresh()

    def make_row(self, step: dict) -> QWidget:
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(12)
        holder = QWidget()
        holder.setFixedWidth(22)
        mark = QHBoxLayout(holder)
        mark.setContentsMargins(0, 0, 0, 0)
        icon = step.get("icon")
        if icon:
            pixmap = QPixmap(36, 36)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#8b8f98" '
                   f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{TASK_ICONS[icon]}</svg>')
            QSvgRenderer(QByteArray(svg.encode())).render(painter)
            painter.end()
            pixmap.setDevicePixelRatio(2)
            picture = QLabel()
            picture.setPixmap(pixmap)
            mark.addWidget(picture, 0, Qt.AlignmentFlag.AlignCenter)
        else:
            rule = QFrame()
            rule.setObjectName("TaskLine")
            rule.setFixedWidth(2)
            mark.addWidget(rule, 0, Qt.AlignmentFlag.AlignHCenter)
        line.addWidget(holder)
        column = QVBoxLayout()
        column.setContentsMargins(0, 9, 0, 9)
        column.setSpacing(2)
        for value, name in ((step.get("text"), "TaskText"), (step.get("detail"), "TaskTarget")):
            if value and value != ".":
                label = QLabel(value)
                label.setObjectName(name)
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setWordWrap(True)
                column.addWidget(label)
        line.addLayout(column, 1)
        return row

    def refresh(self) -> None:
        first = max(0, len(self.rows) - 3)
        for index, row in enumerate(self.rows):
            visible = self.expanded or (self.running and index >= first)
            row.setVisible(visible)
            faded = not self.expanded and self.running and index == first and len(self.rows) > 2
            if faded:
                effect = QGraphicsOpacityEffect(row)
                effect.setOpacity(0.4)
                row.setGraphicsEffect(effect)
            else:
                row.setGraphicsEffect(None)
        self.update_head()

    def finish(self, title: str, failed: str = "") -> None:
        self.add({"icon": "fail" if failed else "done", "text": failed or "완료"})
        self.running, self.title = False, title
        self.timer.stop()
        self.refresh()

    def restore(self, title: str, steps: list[dict]) -> None:
        for step in steps:
            self.add(step)
        self.running, self.title = False, title
        self.timer.stop()
        self.refresh()


class LibraryDelegate(QStyledItemDelegate):
    """웹 라이브러리 카드: 둥근 타일, 올리면 테두리 강조, 아래에 이름과 작은 설명."""

    def paint(self, painter, option, index) -> None:
        view = option.widget
        grid = view.viewMode() == QListWidget.ViewMode.IconMode
        rect = option.rect
        side = 156 if grid else 44
        tile = QRect(rect.x() + 8, rect.y() + (6 if grid else (rect.height() - side) // 2), side, side)
        name, _, meta = str(index.data(Qt.ItemDataRole.DisplayRole) or "").partition("\n")
        text = view.palette().color(QPalette.ColorRole.Text)
        muted = QColor(text)
        muted.setAlpha(140)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        index.data(Qt.ItemDataRole.DecorationRole).paint(painter, tile)
        if option.state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_Selected):
            painter.setPen(QPen(QColor("#4f6ef0"), 2))
            painter.drawRoundedRect(tile, 16 if grid else 10, 16 if grid else 10)
        left = tile.x() if grid else tile.right() + 14
        top = tile.bottom() + 8 if grid else rect.y() + (rect.height() - 38) // 2
        width = side if grid else rect.right() - left - 8
        font = QFont(option.font)
        for value, pixels, weight, color, height in (
                (name, 13, QFont.Weight.DemiBold, text, 20), (meta, 12, QFont.Weight.Normal, muted, 18)):
            font.setPixelSize(pixels)
            font.setWeight(weight)
            painter.setFont(font)
            painter.setPen(color)
            shown = painter.fontMetrics().elidedText(value, Qt.TextElideMode.ElideRight, width)
            painter.drawText(QRect(left, top, width, height),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shown)
            top += height
        painter.restore()


class MainWindow(QMainWindow):
    def __init__(self, db: sqlite3.Connection, engine: LocalEngine):
        super().__init__()
        self.db = db
        self.real_db = db
        self.secret = False
        self.secret_files: set = set()
        self.engine = engine
        self.chat_id = None
        self.model = ""
        self.answer = ""
        self.worker = None
        self.download_worker = None
        self.catalog_worker = None
        self.engine_worker = None
        self.pending_attachments = []
        self.retired_workers = []
        self.capture_overlay = None
        self.setWindowTitle("Local AI Studio")
        self.resize(1080, 740)
        self.setMinimumSize(780, 520)
        self.theme = self.setting("theme", "dark")
        self.hardware = None
        self.bench_worker = None
        self.hardware_worker = None
        self.current_repo = ""
        self.search_worker = None
        self.load_tuning()
        self.build()
        self._build_artifact_panel()
        self.apply_theme()
        self.refresh_chats()
        self.refresh_models()
        self.show_welcome()
        self.hardware_worker = HardwareWorker()
        self.hardware_worker.detected.connect(self.hardware_ready)
        self.hardware_worker.start()

    def _build_artifact_panel(self) -> None:
        """Web-style right-side artifact panel; never opens a modal preview window."""
        self.artifact_dock = QDockWidget("미리보기", self)
        self.artifact_dock.setObjectName("ArtifactDock")
        self.artifact_dock.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea)
        self.artifact_dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable |
            QDockWidget.DockWidgetFeature.DockWidgetMovable
        )
        self.artifact_dock.setMinimumWidth(340)
        self.artifact_dock.resize(470, 600)
        self.artifact_dock.setTitleBarWidget(QWidget())
        panel = QFrame()
        panel.setObjectName("ArtifactPanel")
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)
        header = QHBoxLayout()
        header.setSpacing(2)
        self.artifact_title = QLabel("HTML")
        self.artifact_title.setObjectName("Muted")
        header.addWidget(self.artifact_title, 1)

        def tool(title: str, run, checkable: bool = False) -> QPushButton:
            button = QPushButton(title)
            button.setObjectName("Chip" if checkable else "CodeAction")
            button.setCheckable(checkable)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False: run())
            button.ensurePolished()
            button.setFixedWidth(button.fontMetrics().horizontalAdvance(title) + 24)
            header.addWidget(button)
            return button

        self.artifact_preview_button = tool("미리보기", lambda: self._set_artifact_mode("preview"), True)
        self.artifact_code_button = tool("코드", lambda: self._set_artifact_mode("code"), True)
        header.addSpacing(8)
        tool("↻", lambda: self.show_artifact_preview(self._artifact_language, self._artifact_source)).setToolTip("새로고침")
        tool("복사", self._copy_artifact)
        tool("저장", self._save_artifact)
        tool("✕", self.artifact_dock.hide).setToolTip("미리보기 닫기")
        outer.addLayout(header)
        self.artifact_stack = QStackedWidget()
        # QTextBrowser 대신 Chromium 기반 엔진으로 실제 HTML/CSS/JavaScript 렌더링
        self.artifact_browser = QWebEngineView()
        self.artifact_browser.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        self.artifact_code = QPlainTextEdit()
        self.artifact_code.setReadOnly(True)
        self.artifact_code.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.artifact_stack.addWidget(self.artifact_browser)
        self.artifact_stack.addWidget(self.artifact_code)
        outer.addWidget(self.artifact_stack, 1)
        holder = QWidget()
        holder_layout = QVBoxLayout(holder)
        holder_layout.setContentsMargins(4, 10, 10, 10)
        holder_layout.addWidget(panel)
        self.artifact_dock.setWidget(holder)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.artifact_dock)
        self.artifact_dock.hide()
        self._artifact_source = ""
        self._artifact_language = "html"

    def _set_artifact_mode(self, mode: str) -> None:
        self.artifact_stack.setCurrentIndex(1 if mode == "code" else 0)
        self.artifact_preview_button.setChecked(mode == "preview")
        self.artifact_code_button.setChecked(mode == "code")

    def show_artifact_preview(self, language: str, code: str, mode: str = "preview") -> None:
        self._artifact_language = language or "html"
        self._artifact_source = code
        self.artifact_title.setText((language or "html").upper())
        self.artifact_code.setPlainText(code)
        safe = code
        language = (self._artifact_language or "").lower()
        # HTML 코드 블록은 전체 문서와 조각(fragment) 모두 브라우저 문서로 렌더링한다.
        # script/style/form/link 등은 미리보기 결과에 필요하므로 임의로 제거하지 않는다.
        if language in {"html", "htm"} and not re.search(r"<\s*html\b", safe, re.I):
            safe = (
                "<!doctype html><html lang=\"ko\"><head>"
                "<meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
                "</head><body>" + safe + "</body></html>"
            )
        elif language not in {"html", "htm", "svg"} and not re.search(r"<\s*(html|body|svg)\b", safe, re.I):
            safe = "<pre>" + html.escape(safe) + "</pre>"
        self.artifact_browser.setHtml(safe, QUrl("https://preview.local/"))
        self._set_artifact_mode(mode)
        opening = not self.artifact_dock.isVisible()
        self.artifact_dock.show()
        self.artifact_dock.raise_()
        if opening:  # 웹처럼 창 너비의 45% 정도
            self.resizeDocks([self.artifact_dock], [max(340, min(640, int(self.width() * 0.45), self.width() - 720))], Qt.Orientation.Horizontal)

    def _copy_artifact(self) -> None:
        QApplication.clipboard().setText(self._artifact_source)

    def _save_artifact(self) -> None:
        extension = {"html": "html", "htm": "html", "svg": "svg", "javascript": "js",
                     "typescript": "ts", "python": "py", "markdown": "md"}.get(
                         self._artifact_language, self._artifact_language
                     )
        if not re.fullmatch(r"[a-z0-9]{1,5}", extension):
            extension = "txt"
        path, _ = QFileDialog.getSaveFileName(self, "코드 저장", f"artifact.{extension}", "모든 파일 (*)")
        if path:
            try:
                Path(path).write_text(self._artifact_source, encoding="utf-8")
            except OSError as exc:
                QMessageBox.warning(self, "저장 실패", str(exc))

    def import_project_folder(self) -> None:
        source_text = QFileDialog.getExistingDirectory(self, "가져올 프로젝트 폴더 선택")
        if not source_text:
            return
        source = Path(source_text).resolve()
        if not source.is_dir():
            QMessageBox.warning(self, "프로젝트 가져오기", "선택한 폴더를 찾을 수 없습니다.")
            return
        ignored = {".git", "node_modules", ".venv", "__pycache__", "dist", "build", ".next", ".cache"}
        files = []
        total_bytes = 0
        for item in source.rglob("*"):
            relative = item.relative_to(source)
            if item.is_symlink() or any(part in ignored for part in relative.parts):
                continue
            if item.is_file():
                total_bytes += item.stat().st_size
                files.append((item, relative))
                if len(files) > 5000 or total_bytes > 512 * 1024 * 1024:
                    QMessageBox.warning(
                        self, "프로젝트 가져오기",
                        "프로젝트가 너무 큽니다. 최대 5,000개 파일, 전체 512MB까지 가져올 수 있습니다.",
                    )
                    return
        safe_name = "".join(
            char if char.isalnum() or char in "._- " else "_"
            for char in source.name
        ).strip().replace(" ", "_") or "project"
        destination = WORKSPACE / safe_name
        if destination.exists():
            destination = WORKSPACE / f"{safe_name}_{time.strftime('%Y%m%d_%H%M%S')}"
        try:
            destination.mkdir(parents=True, exist_ok=False)
            for original, relative in files:
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(original, target)
            QMessageBox.information(
                self, "프로젝트 가져오기",
                f"{len(files)}개 파일을 앱 내부 작업공간으로 복사했습니다.\n{destination}",
            )
        except Exception as exc:
            shutil.rmtree(destination, ignore_errors=True)
            QMessageBox.critical(self, "프로젝트 가져오기", str(exc))

    def connected_connectors(self) -> tuple[str, ...]:
        return tuple(name for name in self.setting("connectors", "").split(",") if name in CONNECTOR_TOOLS)

    def setting(self, key: str, default: str) -> str:
        row = self.real_db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def build(self) -> None:
        base = QWidget()
        base.setObjectName("Root")
        self.setCentralWidget(base)
        shell = QHBoxLayout(base)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # 웹 에이전트 화면의 268px 플로팅 사이드바를 Qt 카드로 재구현
        side_holder = QWidget()
        side_holder.setFixedWidth(268)
        holder_layout = QVBoxLayout(side_holder)
        holder_layout.setContentsMargins(0, 0, 0, 0)
        holder_layout.setSpacing(0)
        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFrameShape(QFrame.Shape.NoFrame)
        holder_layout.addWidget(self.sidebar)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(10, 14, 10, 14)
        side.setSpacing(2)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(4, 2, 4, 8)
        brand_row.setSpacing(7)
        mark = QLabel()
        mark.setPixmap(nav_icon("logo", "#4d6ff0").pixmap(18, 18))
        mark.setObjectName("LogoMark")
        brand_row.addWidget(mark)
        brand = QLabel("Local AI Studio")
        brand.setObjectName("Brand")
        brand_row.addWidget(brand)
        beta = QLabel("Beta")
        beta.setObjectName("Beta")
        brand_row.addWidget(beta)
        brand_row.addStretch(1)
        side.addLayout(brand_row)

        self.nav_buttons = {}
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)

        def nav_button(key: str, label: str, handler=None) -> QPushButton:
            button = QPushButton("  " + label)
            button.setObjectName("Nav")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMinimumHeight(39)
            button.setIconSize(QSize(18, 18))
            button.clicked.connect(handler or (lambda checked=False, target=key: self.navigate(target)))
            self.nav_group.addButton(button)
            self.nav_buttons[key] = button
            return button

        new_chat_side = QPushButton("＋  새 채팅")
        new_chat_side.setObjectName("NewChat")
        new_chat_side.setCursor(Qt.CursorShape.PointingHandCursor)
        new_chat_side.setMinimumHeight(40)
        new_chat_side.clicked.connect(lambda checked=False: self.new_chat())
        side.addWidget(new_chat_side)
        side.addSpacing(4)
        nav_button("chat", "채팅").setParent(self.sidebar)  # 웹처럼 버튼 없이 목록을 항상 표시
        self.nav_buttons["chat"].hide()

        self.history_wrap = QFrame()
        self.history_wrap.setObjectName("HistoryWrap")
        
        wrap_layout = QVBoxLayout(self.history_wrap)
        wrap_layout.setContentsMargins(2, 2, 2, 4)
        self.history_search = QLineEdit()
        self.history_search.setPlaceholderText("대화 검색")
        self.history_search.setClearButtonEnabled(True)
        self.history_search.textChanged.connect(self.refresh_chats)
        wrap_layout.addWidget(self.history_search)
        self.history = QListWidget()
        self.history.setObjectName("History")
        self.history.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.history.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.history.setItemDelegate(FadingHistoryDelegate(self.history))
        self.history.setCursor(Qt.CursorShape.PointingHandCursor)
        self.history.itemClicked.connect(self.open_chat)
        self.history.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.history.customContextMenuRequested.connect(self.chat_menu)
        self.history.setMouseTracking(True)
        self.history.itemEntered.connect(self.show_chat_more)
        self.history.viewportEntered.connect(lambda: self.chat_more.hide())
        self.chat_more = QPushButton("⋯", self.history.viewport())
        self.chat_more.setObjectName("More")
        self.chat_more.clicked.connect(
            lambda checked=False: self.chat_menu(self.chat_more.geometry().center()))
        self.chat_more.hide()
        self.history.verticalScrollBar().valueChanged.connect(lambda value: self.chat_more.hide())
        wrap_layout.addWidget(self.history)
        side.addWidget(self.history_wrap, 1)

        side.addWidget(nav_button("library", "라이브러리"))
        side.addWidget(nav_button("models", "모델 관리"))
        side.addWidget(nav_button("connector", "커넥터"))
        side.addWidget(nav_button("image", "이미지 생성"))
        divider = QFrame()
        divider.setObjectName("Divider")
        side.addWidget(divider)
        side.addSpacing(6)
        side.addWidget(nav_button("settings", "설정"))
        self.nav_buttons["chat"].setChecked(True)
        shell.addWidget(side_holder)

        column = QWidget()
        column_layout = QVBoxLayout(column)
        column_layout.setContentsMargins(0, 12, 12, 12)
        column_layout.setSpacing(0)
        self.stack = QStackedWidget()
        column_layout.addWidget(self.stack, 1)

        self.chat_page_widget = self.chat_page()
        self.image_page = self.image_screen()
        self.model_page = self.models_page()
        self.settings_page = self.settings_screen()
        self.library_page_widget = self.library_page()
        self.stack.addWidget(self.chat_page_widget)
        self.stack.addWidget(self.library_page_widget)
        self.stack.addWidget(self.image_page)
        self.stack.addWidget(self.model_page)
        self.connector_page = ConnectorsPage(self.centered_column, self)
        self.stack.addWidget(self.connector_page)
        shell.addWidget(column, 1)

    def chat_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("Page")
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(22, 0, 22, 0)
        page_layout.setSpacing(0)
        outer = QHBoxLayout()
        outer.addStretch(1)
        column = QWidget()
        column.setMaximumWidth(820)
        self.chat_column = column
        outer.addWidget(column, 100)
        outer.addStretch(1)

        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 8, 0, 12)
        layout.setSpacing(8)
        self.chat_layout = layout

        # 웹 버전 상단 모델 선택 행
        top = QFrame()
        top.setObjectName("ChatTop")
        top_row = QHBoxLayout(top)
        top_row.setContentsMargins(0, 0, 0, 2)
        top_row.setSpacing(10)
        self.model_box = QComboBox()
        self.model_box.setFixedHeight(36)
        self.model_box.setObjectName("ModelSelector")
        self.model_box.setToolTip("대화 모델 바꾸기")
        self.model_box.setPlaceholderText("모델 선택")
        self.model_box.currentIndexChanged.connect(lambda index: self.set_model(self.model_box.currentData() or ""))
        self.model_box.currentIndexChanged.connect(lambda index: self.fit_model_box())
        top_row.addWidget(self.model_box)
        self.status = StatusPill("○ 모델 미선택")
        self.status.hide()
        top_row.addWidget(self.status)
        top_row.addStretch(1)
        self.secret_button = QPushButton()
        self.secret_button.setObjectName("Quiet")
        self.secret_button.setToolTip("시크릿 채팅")
        self.secret_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.secret_button.clicked.connect(lambda checked=False: self.toggle_secret())
        self.paint_secret_button()
        top_row.addWidget(self.secret_button)
        # 웹처럼 모델 선택 행은 가운데 채팅 열이 아니라 본문 왼쪽 끝에 둔다.
        top_row.setContentsMargins(0, 8, 0, 2)
        page_layout.addWidget(top)
        page_layout.addLayout(outer, 1)

        self.chat_header = QWidget()
        header = QHBoxLayout(self.chat_header)
        header.setContentsMargins(0, 0, 0, 0)
        self.chat_title = QLabel("새 채팅")
        self.chat_title.setObjectName("PageTitle")
        header.addWidget(self.chat_title, 1)
        delete = QPushButton("채팅 삭제")
        delete.setObjectName("Quiet")
        delete.setCursor(Qt.CursorShape.PointingHandCursor)
        delete.clicked.connect(lambda checked=False: self.delete_chat())
        header.addWidget(delete)
        self.chat_header.hide()  # 웹 에이전트 화면처럼 대화 제목 행은 표시하지 않음

        self.welcome_box = QWidget()
        welcome = QVBoxLayout(self.welcome_box)
        welcome.setContentsMargins(0, 0, 0, 12)
        welcome.setSpacing(8)
        welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo_row = QHBoxLayout()
        logo_row.setSpacing(8)
        logo_row.addStretch(1)
        welcome_mark = QLabel()
        welcome_mark.setPixmap(nav_icon("logo", "#4d6ff0").pixmap(18, 18))
        welcome_mark.setObjectName("LogoMark")
        logo_row.addWidget(welcome_mark)
        welcome_brand = QLabel("Local AI Studio")
        welcome_brand.setObjectName("Brand")
        logo_row.addWidget(welcome_brand)
        logo_row.addStretch(1)
        welcome.addLayout(logo_row)
        welcome.addSpacing(6)
        self.welcome_title = QLabel("")
        self.welcome_title.setObjectName("Title")
        self.welcome_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.welcome_title.setWordWrap(True)
        welcome.addWidget(self.welcome_title)
        self.welcome_hint = QLabel("")
        self.welcome_hint.setObjectName("Muted")
        self.welcome_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.welcome_hint.setTextFormat(Qt.TextFormat.RichText)
        self.welcome_hint.linkActivated.connect(lambda _link: self.navigate("models"))
        welcome.addWidget(self.welcome_hint)
        welcome.addSpacing(8)
        examples = QHBoxLayout()
        examples.setSpacing(8)
        examples.addStretch(1)
        for label, prompt in EXAMPLE_PROMPTS:
            chip = QPushButton(label)
            chip.setObjectName("Example")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda checked=False, text=prompt: self.use_example(text))
            examples.addWidget(chip)
        examples.addStretch(1)
        welcome.addLayout(examples)
        layout.addWidget(self.welcome_box)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.message_root = QWidget()
        self.message_root.setObjectName("Messages")
        self.messages = QVBoxLayout(self.message_root)
        self.messages.setContentsMargins(0, 8, 8, 8)
        self.messages.setSpacing(20)
        self.messages.addStretch(1)
        self.scroll.setWidget(self.message_root)
        layout.addWidget(self.scroll, 1)

        composer = QFrame()
        composer.setObjectName("Composer")
        composer_layout = QVBoxLayout(composer)
        composer_layout.setContentsMargins(10, 9, 10, 9)
        composer_layout.setSpacing(4)

        input_row = QHBoxLayout()
        input_row.setSpacing(7)
        self.attach_button = QPushButton("＋")
        self.attach_button.setObjectName("Attach")
        self.attach_button.setToolTip("이미지·텍스트·코드 파일 첨부")
        self.attach_button.setFixedSize(38, 38)
        self.attach_button.clicked.connect(self.show_attach_menu)
        input_row.addWidget(self.attach_button, 0, Qt.AlignmentFlag.AlignBottom)

        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("메시지를 입력하세요")
        self.input.setMinimumHeight(38)
        self.input.setMaximumHeight(150)
        self.input.setFixedHeight(40)
        self.input.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.input.installEventFilter(self)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.new_chat_shortcut)
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.focus_input_shortcut)
        QShortcut(QKeySequence("Escape"), self, activated=self.escape_shortcut)
        self.input.textChanged.connect(self.fit_input_height)
        input_row.addWidget(self.input, 1)

        self.send = QPushButton("↑")
        self.send.setObjectName("Send")
        self.send.setFixedSize(38, 38)
        self.send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send.clicked.connect(self.send_message)
        input_row.addWidget(self.send, 0, Qt.AlignmentFlag.AlignBottom)
        composer_layout.addLayout(input_row)

        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.attachment_info = QLabel("")
        self.attachment_info.setObjectName("Muted")
        self.attachment_info.hide()
        tools.addWidget(self.attachment_info)

        self.clear_attachments_button = QPushButton("비우기")
        self.clear_attachments_button.setObjectName("Quiet")
        self.clear_attachments_button.clicked.connect(self.clear_pending_attachments)
        self.clear_attachments_button.hide()
        tools.addWidget(self.clear_attachments_button)

        tools.addStretch(1)
        self.agent_mode = QPushButton("태스크 모드")
        self.agent_mode.setObjectName("Chip")
        self.agent_mode.setCheckable(True)
        self.agent_mode.setFixedHeight(30)
        self.agent_mode.setCursor(Qt.CursorShape.PointingHandCursor)
        self.agent_mode.setToolTip("여러 단계의 작업을 수행하고 진행 상황을 타임라인으로 보여줍니다.")
        self.agent_mode.hide()  # ＋ 메뉴에서 켜고, 켜졌을 때만 칩으로 보인다
        self.agent_mode.toggled.connect(self.agent_mode.setVisible)
        tools.addWidget(self.agent_mode)
        composer_layout.addLayout(tools)
        layout.addWidget(composer)

        self.disclaimer = QLabel("AI는 실수할 수 있어요.")
        self.disclaimer.setObjectName("Muted")
        self.disclaimer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.disclaimer)

        self.set_empty_chat(True)
        return page

    def set_empty_chat(self, empty: bool) -> None:
        """빈 채팅은 환영 문구와 입력창을 가운데에, 대화가 시작되면 입력창을 아래로 내린다."""
        layout = self.chat_layout
        self.welcome_box.setVisible(empty)
        self.scroll.setVisible(not empty)
        self.chat_header.setVisible(False)
        self.chat_column.setMaximumWidth(760)
        # 빈 화면에서는 환영 영역이 남은 높이를 차지하고, 내부 콘텐츠는 중앙에 정렬
        layout.setStretch(layout.indexOf(self.welcome_box), 1 if empty else 0)
        layout.setStretch(layout.indexOf(self.scroll), 1 if not empty else 0)

    def fit_input_height(self) -> None:
        document_height = int(self.input.document().size().height())
        # QPlainTextEdit 의 문서 높이는 px 가 아니라 줄 수다
        height = max(40, min(168, document_height * self.input.fontMetrics().lineSpacing() + 18))
        self.input.setFixedHeight(height)
        self.input.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if height == 168
                                              else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def scroll_to_bottom(self) -> None:
        bar = self.scroll.verticalScrollBar()
        QTimer.singleShot(0, lambda: bar.setValue(bar.maximum()))

    def library_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("Page")
        root = self.centered_column(page)
        root.setSpacing(0)

        header = QHBoxLayout()
        header.setContentsMargins(0, 6, 0, 10)
        header.setSpacing(10)
        title_wrap = QWidget()
        title_layout = QVBoxLayout(title_wrap)
        title_layout.setContentsMargins(0, 0, 0, 0)
        title_layout.setSpacing(1)
        title = QLabel("라이브러리")
        title.setObjectName("LibraryTitle")
        title_layout.addWidget(title)
        subtitle = QLabel("생성한 이미지와 첨부파일, 작업공간 파일을 모아봅니다.")
        subtitle.setObjectName("LibrarySubtitle")
        title_layout.addWidget(subtitle)
        header.addWidget(title_wrap)
        header.addStretch(1)
        toggle = QFrame()
        toggle.setObjectName("Toggle")
        toggle.setFixedHeight(38)
        toggle_row = QHBoxLayout(toggle)
        toggle_row.setContentsMargins(3, 3, 3, 3)
        toggle_row.setSpacing(2)
        self.lib_view_group = QButtonGroup(self)
        self.lib_view_grid = QPushButton("▦")
        self.lib_view_grid.setToolTip("격자 보기")
        self.lib_view_list = QPushButton("☰")
        self.lib_view_list.setToolTip("목록 보기")
        for button, mode in ((self.lib_view_grid, "grid"), (self.lib_view_list, "list")):
            button.setObjectName("ViewToggle")
            button.setFixedSize(34, 32)
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, m=mode: self.set_library_view(m))
            self.lib_view_group.addButton(button)
            toggle_row.addWidget(button)
        self.lib_view_grid.setChecked(True)
        header.addWidget(toggle)
        self.lib_search = QLineEdit()
        self.lib_search.setObjectName("Search")
        self.lib_search.setPlaceholderText("라이브러리 검색")
        self.lib_search.setClearButtonEnabled(True)
        self.lib_search.setFixedSize(240, 38)
        self.lib_search.textChanged.connect(self.filter_library)
        header.addWidget(self.lib_search)
        root.addLayout(header)

        tab_row = QHBoxLayout()
        tab_row.setContentsMargins(0, 2, 0, 12)
        tab_row.setSpacing(4)
        self.lib_group = QButtonGroup(self)
        self.lib_kind = ""
        for label, kind in (("모두", ""), ("이미지", "image"), ("웹페이지", "web"), ("문서", "doc")):
            chip = QPushButton(label)
            chip.setObjectName("Tab")
            chip.setCheckable(True)
            chip.setChecked(not kind)
            chip.clicked.connect(lambda checked=False, k=kind: self.set_library_kind(k))
            self.lib_group.addButton(chip)
            tab_row.addWidget(chip)
        tab_row.addStretch(1)
        root.addLayout(tab_row)

        self.lib_empty = QLabel("아직 파일이 없어요\n대화의 파일과 AI가 만든 결과가 모여요")
        self.lib_empty.setObjectName("EmptyState")
        self.lib_empty.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.lib_empty.setContentsMargins(0, 90, 0, 0)
        root.addWidget(self.lib_empty, 1)

        self.lib_content = QWidget()
        content = QHBoxLayout(self.lib_content)
        content.setContentsMargins(0, 0, 0, 12)
        content.setSpacing(12)
        self.lib_images = QListWidget()
        self.lib_images.setObjectName("LibraryGrid")
        self.lib_images.setMovement(QListWidget.Movement.Static)
        self.lib_images.setUniformItemSizes(True)
        self.lib_images.itemDoubleClicked.connect(self.open_library_item)
        self.lib_images.setItemDelegate(LibraryDelegate(self.lib_images))
        self.lib_images.setMouseTracking(True)
        self.lib_images.currentItemChanged.connect(lambda current, previous: self.preview_library_file(current))
        self.lib_images.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.lib_images.customContextMenuRequested.connect(self.library_menu)
        content.addWidget(self.lib_images, 3)
        self.lib_preview = QPlainTextEdit()
        self.lib_preview.setObjectName("LibraryPreview")
        self.lib_preview.setReadOnly(True)
        self.lib_preview.hide()
        content.addWidget(self.lib_preview, 2)
        root.addWidget(self.lib_content, 1)
        for button in page.findChildren(QPushButton):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        return page

    def model_label(self, filename: str) -> str:
        for entry in MODEL_CATALOG:
            if self.saved_file_for(entry) == filename:
                return entry["name"]
        name = re.sub(r"\.gguf$", "", filename, flags=re.I)
        name = re.sub(r"[-_.](i?q\d\w*|f16|f32|bf16)$", "", name, flags=re.I)
        return name.replace("-", " ").replace("_", " ")

    def centered_column(self, page: QWidget) -> QVBoxLayout:
        outer = QHBoxLayout(page)
        outer.setContentsMargins(26, 6, 26, 0)
        content = QWidget()
        content.setMaximumWidth(1100)
        outer.addStretch(1)
        outer.addWidget(content, 100)
        outer.addStretch(1)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        return layout

    def set_library_kind(self, kind: str) -> None:
        self.lib_kind = kind
        self.filter_library()

    def filter_library(self) -> None:
        query = self.lib_search.text().strip().casefold()
        shown = 0
        for index in range(self.lib_images.count()):
            item = self.lib_images.item(index)
            visible = (not query or query in item.text().split("\n")[0].casefold()) and (
                not self.lib_kind or item.data(Qt.ItemDataRole.UserRole + 1) == self.lib_kind)
            item.setHidden(not visible)
            shown += visible
        self.lib_empty.setVisible(not shown)
        self.lib_content.setVisible(bool(shown))

    def library_menu(self, pos) -> None:
        item = self.lib_images.itemAt(pos)
        if item is None:
            return
        path = Path(item.data(Qt.ItemDataRole.UserRole))
        menu = QMenu(self)
        menu.addAction("열기", lambda: self.open_library_item(item))
        menu.addAction("폴더 열기", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent))))
        menu.exec(self.lib_images.viewport().mapToGlobal(pos))

    def set_library_view(self, mode: str) -> None:
        if not hasattr(self, "lib_images"):
            return
        grid = mode == "grid"
        self.lib_view_grid.setChecked(grid)
        self.lib_view_list.setChecked(not grid)
        self.lib_images.setViewMode(
            QListWidget.ViewMode.IconMode if grid else QListWidget.ViewMode.ListMode
        )
        self.lib_images.setIconSize(QSize(156, 156) if grid else QSize(42, 42))
        self.lib_images.setGridSize(QSize(184, 210) if grid else QSize())
        self.lib_images.setSpacing(10 if grid else 3)
        self.lib_images.setWrapping(grid)
        self.lib_images.setWordWrap(False)
        self.lib_images.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.lib_images.setResizeMode(QListWidget.ResizeMode.Adjust)
        for index in range(self.lib_images.count()):
            item = self.lib_images.item(index)
            item.setSizeHint(QSize(184, 210) if grid else QSize(0, 58))
        self.lib_images.doItemsLayout()

    def fit_model_box(self) -> None:
        """웹처럼 선택한 모델명 길이에 맞춰 화살표가 이름 바로 옆에 오게 한다."""
        self.model_box.ensurePolished()
        text = self.model_box.currentText() or "모델 선택"
        width = self.model_box.fontMetrics().horizontalAdvance(text) + 48
        self.model_box.setFixedWidth(min(300, width))
        self.model_box.view().setMinimumWidth(min(360, self.model_box.view().sizeHintForColumn(0) + 32))

    def library_tile(self, pixmap: QPixmap, kind: str = "doc") -> QPixmap:
        """웹 라이브러리처럼 둥근 테두리의 정사각 타일을 만든다."""
        tile = QPixmap(156, 156)
        tile.fill(Qt.GlobalColor.transparent)
        painter = QPainter(tile)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shape = QPainterPath()
        shape.addRoundedRect(0.5, 0.5, 155, 155, 16, 16)
        painter.fillPath(shape, QColor(128, 128, 128, 28))
        if pixmap.isNull():
            path = ('<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>'
                    if kind == "web" else
                    '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13h6M9 17h6"/>')
            svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#8b8f98" '
                   f'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">{path}</svg>')
            QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(54, 54, 48, 48))
        else:
            scaled = pixmap.scaled(156, 156, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                   Qt.TransformationMode.SmoothTransformation)
            painter.setClipPath(shape)
            painter.drawPixmap((156 - scaled.width()) // 2, (156 - scaled.height()) // 2, scaled)
            painter.setClipping(False)
        painter.setPen(QColor(128, 128, 128, 70))
        painter.drawPath(shape)
        painter.end()
        return tile

    def refresh_library(self) -> None:
        image_suffixes = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
        self.lib_images.clear()
        self.lib_preview.hide()
        paths = []
        for folder in (OUTPUT_DIR, DATA / "attachments"):
            if folder.is_dir():
                paths += [p for p in folder.iterdir() if p.is_file() and not p.is_symlink()]
        if WORKSPACE.is_dir():
            count = 0
            for current, dirs, names in os.walk(WORKSPACE):
                dirs[:] = [name for name in dirs if name not in SKIP_DIRECTORIES and not name.startswith(".")]
                found = [Path(current) / name for name in names]
                paths += [p for p in found if not p.is_symlink()]
                count += len(found)
                if count >= 500:
                    break
        paths.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for path in paths[:500]:
            suffix = path.suffix.lower()
            kind = "image" if suffix in image_suffixes else ("web" if suffix in {".html", ".htm"} else "doc")
            item = QListWidgetItem(path.name)
            item.setTextAlignment(Qt.AlignmentFlag.AlignLeft)
            pixmap = QPixmap(str(path)) if kind == "image" else QPixmap()
            item.setIcon(QIcon(self.library_tile(pixmap, kind)))
            try:
                size_text = f"{path.stat().st_size / 1024:.0f} KB"
            except OSError:
                size_text = "크기 확인 불가"
            kind_text = {"image": "이미지", "web": "웹페이지"}.get(kind, "문서")
            item.setText(f"{path.name}\n{kind_text} · {size_text}")
            item.setToolTip(f"{path.name}\n{size_text}")
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setData(Qt.ItemDataRole.UserRole + 1, kind)
            self.lib_images.addItem(item)
        self.set_library_view("grid" if self.lib_view_grid.isChecked() else "list")
        self.filter_library()

    def preview_library_file(self, item) -> None:
        path = Path(item.data(Qt.ItemDataRole.UserRole)) if item else None
        if not path or path.suffix.lower() not in TEXT_EXTENSIONS:
            self.lib_preview.hide()
            return
        try:
            if path.stat().st_size > 256 * 1024:
                self.lib_preview.setPlainText("파일이 커서 미리보기를 생략했습니다. (256KB 초과)")
            else:
                self.lib_preview.setPlainText(path.read_text(encoding="utf-8", errors="replace"))
        except OSError as exc:
            self.lib_preview.setPlainText(f"열 수 없습니다: {exc}")
        self.lib_preview.show()

    def open_library_item(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if path and not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            QMessageBox.warning(self, "라이브러리", "기본 앱으로 파일을 열지 못했습니다.")

    def load_tuning(self) -> None:
        for key, cast in (("ctx", int), ("max_tokens", int), ("temperature", float)):
            raw = self.setting("tune_" + key, "")
            try:
                if raw:
                    TUNING[key] = cast(raw)
            except ValueError:
                pass

    def save_tuning(self) -> None:
        previous_ctx = TUNING["ctx"]
        TUNING["ctx"] = self.ctx_box.currentData()
        TUNING["max_tokens"] = self.tokens_box.currentData()
        TUNING["temperature"] = self.temp_box.currentData()
        for key in ("ctx", "max_tokens", "temperature"):
            self.real_db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", ("tune_" + key, str(TUNING[key])))
        self.real_db.commit()
        if TUNING["ctx"] != previous_ctx and self.engine.is_running():
            self.perf_note.setText("컨텍스트 길이는 모델을 다시 실행하면 적용돼요.")
        else:
            self.perf_note.setText("")

    def hardware_ready(self, info: dict) -> None:
        self.hardware = info
        parts = [f"CPU 스레드 {info['threads']}개"]
        if info.get("ram_total_gb"):
            parts.append(f"RAM {info['ram_total_gb']:.1f}GB (여유 {info['ram_free_gb']:.1f}GB)")
        gpus = info.get("gpus") or []
        if gpus:
            names = []
            for gpu in gpus:
                names.append(gpu["name"] + (f" {gpu['vram_gb']:.0f}GB" if gpu.get("vram_gb") else ""))
            parts.append("GPU " + ", ".join(names))
        else:
            parts.append("GPU 정보 없음 (CPU로 실행)")
        self.hw_label.setText("  ·  ".join(parts))
        budget = model_budget_gb(info)
        if budget:
            billions = budget / 0.62
            text = (f"이 PC에는 약 {budget:.1f}GB 이하 모델 파일(Q4 기준 약 {billions:.0f}B 파라미터 이하)이 "
                    "쾌적할 것으로 보여요. 대략적인 추정이에요.")
        else:
            text = ""
        self.recommend_label.setText(text)
        self.recommend_label.setVisible(bool(text))
        self.refresh_models()

    def run_benchmark(self) -> None:
        if self.bench_worker and self.bench_worker.isRunning():
            return
        if not self.engine.is_running():
            self.bench_result.setText("모델을 먼저 실행해 주세요.")
            return
        self.bench_button.setEnabled(False)
        self.bench_result.setText("측정 중… (짧은 답변 하나를 생성합니다)")
        self.bench_worker = BenchWorker()
        self.bench_worker.finished_ok.connect(self.benchmark_done)
        self.bench_worker.failed.connect(self.benchmark_failed)
        self.bench_worker.start()

    def benchmark_done(self, result: dict) -> None:
        self.bench_button.setEnabled(True)
        parts = []
        if result.get("generation_tps"):
            parts.append(f"생성 {result['generation_tps']} token/s")
        if result.get("prompt_tps"):
            parts.append(f"입력 처리 {result['prompt_tps']} token/s")
        parts.append(f"{result['tokens']}토큰 · 총 {result['elapsed_s']}초")
        self.bench_result.setText(f"{self.engine.backend.upper()} · " + " · ".join(parts))

    def benchmark_failed(self, message: str) -> None:
        self.bench_button.setEnabled(True)
        self.bench_result.setText("측정 실패: " + message[:160])

    def page_shell(self, title: str, subtitle: str, scroll: bool = False) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        page.setObjectName("Page")
        outer = QHBoxLayout(page)
        outer.setContentsMargins(26, 0, 26, 0)
        outer.addStretch(1)
        column = QWidget()
        column.setMaximumWidth(1100)
        outer.addWidget(column, 100)
        outer.addStretch(1)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 18, 0, 18)
        layout.setSpacing(14)
        heading = QLabel(title)
        heading.setObjectName("Title")
        layout.addWidget(heading)
        sub = QLabel(subtitle)
        sub.setObjectName("Muted")
        sub.setWordWrap(True)
        layout.addWidget(sub)
        layout.addSpacing(4)
        if scroll:
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            inner = QWidget()
            inner.setObjectName("Messages")
            inner_layout = QVBoxLayout(inner)
            inner_layout.setContentsMargins(0, 0, 8, 8)
            inner_layout.setSpacing(14)
            area.setWidget(inner)
            layout.addWidget(area, 1)
            return page, inner_layout
        return page, layout

    def card(self, title: str, note: str = "") -> tuple[QFrame, QVBoxLayout]:
        frame = QFrame()
        frame.setObjectName("Card")
        box = QVBoxLayout(frame)
        box.setContentsMargins(16, 16, 16, 16)
        box.setSpacing(10)
        head = QLabel(title)
        head.setObjectName("CardTitle")
        box.addWidget(head)
        if note:
            hint = QLabel(note)
            hint.setObjectName("Muted")
            hint.setWordWrap(True)
            box.addWidget(hint)
        return frame, box

    def setting_row(self, label: str, widget: QWidget, note: str = "") -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(14)
        text = QVBoxLayout()
        text.setSpacing(2)
        name = QLabel(label)
        text.addWidget(name)
        if note:
            hint = QLabel(note)
            hint.setObjectName("Muted")
            hint.setWordWrap(True)
            text.addWidget(hint)
        row.addLayout(text, 1)
        row.addWidget(widget)
        return row

    def path_row(self, label: str, value: str) -> QVBoxLayout:
        box = QVBoxLayout()
        box.setSpacing(2)
        name = QLabel(label)
        name.setObjectName("Muted")
        box.addWidget(name)
        row = QHBoxLayout()
        path = QLabel("••••••••••••••••••••")
        path.setObjectName("MaskedPath")
        path.setWordWrap(True)
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path.setProperty("revealed", False)
        row.addWidget(path, 1)
        reveal_button = QPushButton("표시")
        reveal_button.setObjectName("Quiet")
        reveal_button.setCursor(Qt.CursorShape.PointingHandCursor)
        def toggle_path(checked=False, target=path, button=reveal_button, full_value=value):
            revealed = not bool(target.property("revealed"))
            target.setProperty("revealed", revealed)
            target.setText(full_value if revealed else "••••••••••••••••••••")
            button.setText("숨기기" if revealed else "표시")
        reveal_button.clicked.connect(toggle_path)
        row.addWidget(reveal_button)
        copy_button = QPushButton("경로 복사")
        copy_button.setObjectName("Quiet")
        copy_button.setToolTip(f"{label} 경로를 클립보드에 복사")
        copy_button.clicked.connect(lambda checked=False, text=value: QApplication.clipboard().setText(text))
        row.addWidget(copy_button)
        box.addLayout(row)
        return box

    # ---- 이미지 생성 ----
    def image_screen(self) -> QWidget:
        page, layout = self.page_shell("이미지 생성", "", scroll=True)
        self.img_worker = None
        self.img_dl = None

        workspace = QGridLayout()
        workspace.setContentsMargins(0, 0, 0, 0)
        workspace.setHorizontalSpacing(12)
        workspace.setVerticalSpacing(12)
        workspace.setColumnStretch(0, 6)
        workspace.setColumnStretch(1, 5)

        prompt_card, prompt_box = self.card("프롬프트")
        self.img_prompt = QPlainTextEdit()
        self.img_prompt.setPlaceholderText("만들 이미지를 영어로 설명하세요. 예: a cute baby fox in a forest, watercolor")
        self.img_prompt.setMinimumHeight(112)
        self.img_prompt.setMaximumHeight(180)
        prompt_box.addWidget(self.img_prompt)

        controls = QHBoxLayout()
        self.img_model = QComboBox()
        self.img_model.setMinimumWidth(180)
        controls.addWidget(self.img_model, 1)
        self.img_size = QComboBox()
        for label, size in (("512 × 512", (512, 512)), ("512 × 768 세로", (512, 768)),
                            ("768 × 512 가로", (768, 512)), ("768 × 768", (768, 768)),
                            ("1024 × 1024", (1024, 1024))):
            self.img_size.addItem(label, size)
        self.img_size.setFixedWidth(150)
        controls.addWidget(self.img_size)
        prompt_box.addLayout(controls)

        self.img_negative = QLineEdit()
        self.img_negative.setPlaceholderText("네거티브 프롬프트 (선택)")
        prompt_box.addWidget(self.img_negative)

        advanced = QHBoxLayout()
        self.img_steps = QLineEdit()
        self.img_steps.setPlaceholderText("스텝 (선택)")
        self.img_steps.setMaximumWidth(110)
        self.img_seed = QLineEdit()
        self.img_seed.setPlaceholderText("시드 (선택)")
        self.img_seed.setMaximumWidth(130)
        advanced.addWidget(self.img_steps)
        advanced.addWidget(self.img_seed)
        advanced.addStretch(1)
        self.img_cancel = QPushButton("취소")
        self.img_cancel.setObjectName("Ghost")
        self.img_cancel.setVisible(False)
        self.img_cancel.clicked.connect(lambda: self.img_worker and self.img_worker.cancel())
        self.img_go = QPushButton("이미지 생성")
        self.img_go.setObjectName("Primary")
        self.img_go.clicked.connect(self.image_generate_clicked)
        advanced.addWidget(self.img_cancel)
        advanced.addWidget(self.img_go)
        prompt_box.addLayout(advanced)
        self.img_bar = QProgressBar()
        self.img_bar.setTextVisible(False)
        self.img_bar.setFixedHeight(5)
        self.img_bar.setVisible(False)
        prompt_box.addWidget(self.img_bar)
        self.img_status = QLabel("")
        self.img_status.setObjectName("Muted")
        self.img_status.setWordWrap(True)
        prompt_box.addWidget(self.img_status)
        prompt_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        # 웹 버전의 작업 흐름처럼 입력·설정은 왼쪽, 결과 미리보기는 오른쪽.
        workspace.addWidget(prompt_card, 0, 0, Qt.AlignmentFlag.AlignTop)

        result_card, result_box = self.card("생성 결과")
        self.img_view = QLabel("생성된 이미지가 여기에 표시됩니다")
        self.img_view.setObjectName("ImageResult")
        self.img_view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_view.setFixedHeight(440)
        self.img_view.setWordWrap(True)
        result_box.addWidget(self.img_view)
        self.img_result_save = QPushButton("PNG 저장")
        self.img_result_save.setObjectName("Ghost")
        self.img_result_save.setEnabled(False)
        self.img_result_save.clicked.connect(self.save_generated_image)
        result_box.addWidget(self.img_result_save, 0, Qt.AlignmentFlag.AlignRight)
        result_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        workspace.addWidget(result_card, 0, 1, Qt.AlignmentFlag.AlignTop)

        layout.addLayout(workspace)
        return page

    def refresh_image_history(self) -> None:
        if not hasattr(self, "img_gallery"):
            return
        self.img_gallery.clear()
        if not OUTPUT_DIR.is_dir():
            return
        files = sorted(
            (x for x in OUTPUT_DIR.iterdir() if x.is_file() and x.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}),
            key=lambda x: x.stat().st_mtime,
            reverse=True,
        )[:24]
        for path in files:
            pixmap = QPixmap(str(path))
            item = QListWidgetItem()
            item.setText(path.stem[:22])
            item.setToolTip("생성 이미지")
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            if not pixmap.isNull():
                item.setIcon(QIcon(pixmap.scaled(92, 76, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)))
            self.img_gallery.addItem(item)

    def open_generated_image(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if not path:
            return
        pixmap = QPixmap(path)
        if not pixmap.isNull():
            self.img_view.setPixmap(pixmap.scaled(640, 640, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self.img_result_save.setEnabled(True)
            self.img_result_path = Path(path)

    def save_generated_image(self) -> None:
        path = getattr(self, "img_result_path", None)
        if not path or not path.is_file():
            return
        target, _ = QFileDialog.getSaveFileName(
            self, "이미지 저장", "Local-AI-Studio.png", "PNG 이미지 (*.png)"
        )
        if target:
            if not target.lower().endswith(".png"):
                target += ".png"
            try:
                shutil.copy2(path, target)
            except OSError as exc:
                QMessageBox.warning(self, "저장 실패", str(exc))

    def refresh_image_models(self) -> None:
        current = self.img_model.currentData()
        self.img_model.clear()
        for path in list_image_models():
            self.img_model.addItem(path.name, str(path))
        if current:
            index = self.img_model.findData(current)
            if index >= 0:
                self.img_model.setCurrentIndex(index)
        if not self.img_model.count():
            self.img_model.addItem("모델 없음 · 아래에서 받기", "")
        if not engine_available():
            self.img_status.setText("이 빌드에는 이미지 엔진이 들어 있지 않습니다. 새로 빌드한 ZIP을 사용하세요.")

    def image_model_download(self, repo: str) -> None:
        if not repo:
            self.show_progress_text("이미지 모델 저장소 주소가 비어 있습니다.")
            QMessageBox.warning(self, "이미지 모델 다운로드", "저장소 주소를 확인할 수 없습니다.")
            return
        catalog = getattr(self, "img_catalog_worker", None)
        if self.img_dl is not None or (catalog is not None and catalog.isRunning()):
            self.show_progress_text("이미지 모델 다운로드가 이미 진행 중입니다.")
            return
        progress, _ = self.model_progress_widgets()
        progress.setRange(0, 0)
        progress.setVisible(True)
        self.show_progress_text(f"{repo} 파일 목록을 확인하고 있습니다…")
        self.img_catalog_worker = HuggingFaceCatalogWorker(repo)
        self.img_catalog_worker.completed.connect(
            lambda ok, msg, files, r=repo: self.image_catalog_done(r, ok, msg, files)
        )
        self.img_catalog_worker.start()

    def image_catalog_done(self, repo: str, ok: bool, message: str, files) -> None:
        progress, _ = self.model_progress_widgets()
        chosen = pick_image_file(files) if ok else None
        if not chosen:
            progress.setRange(0, 100)
            progress.setVisible(False)
            detail = message if not ok else "이 저장소에서 다운로드할 수 있는 GGUF 이미지 모델 파일을 찾지 못했습니다."
            self.show_progress_text(detail)
            QMessageBox.warning(self, "이미지 모델 다운로드", detail)
            return
        size = chosen.get("size")
        detail = f"{chosen['name']}" + (f" · {size / 1024 ** 3:.1f} GB" if size else "")
        progress.setRange(0, 0)
        progress.setVisible(True)
        self.show_progress_text(f"{detail} 다운로드를 시작합니다…")
        self.img_dl = ModelDownloadWorker(repo, chosen["name"], IMAGE_MODEL_DIR, IMAGE_MODEL_SUFFIXES)
        self.img_dl.progress.connect(self.image_dl_progress)
        self.img_dl.completed.connect(self.image_dl_finished)
        self.img_dl.start()

    def image_dl_progress(self, percent: int, message: str) -> None:
        progress, _ = self.model_progress_widgets()
        progress.setVisible(True)
        if percent < 0:
            progress.setRange(0, 0)
        else:
            progress.setRange(0, 100)
            progress.setValue(percent)
        self.show_progress_text(message)

    def image_dl_finished(self, ok: bool, message: str, path: str) -> None:
        self.img_dl = None
        progress, _ = self.model_progress_widgets()
        progress.setRange(0, 100)
        progress.setValue(100 if ok else 0)
        progress.setVisible(False)
        self.show_progress_text(message)
        if not ok:
            QMessageBox.warning(self, "이미지 모델 다운로드", message)
            return
        self.refresh_image_models()
        index = self.img_model.findData(path)
        if index >= 0:
            self.img_model.setCurrentIndex(index)
        self.rebuild_model_cards()

    def image_generate_clicked(self) -> None:
        model = self.img_model.currentData()
        prompt = self.img_prompt.toPlainText().strip()
        if not model:
            self.img_status.setText("먼저 아래에서 이미지 모델을 받아 주세요.")
            return
        if not prompt:
            self.img_status.setText("프롬프트를 입력하세요.")
            return
        width, height = self.img_size.currentData()
        defaults = default_params(model)
        steps = int(self.img_steps.text()) if self.img_steps.text().strip().isdigit() else defaults["steps"]
        seed = self.img_seed.text().strip() or "-1"
        self.img_go.setEnabled(False)
        self.img_cancel.setVisible(True)
        self.img_bar.setRange(0, 0)
        self.img_bar.setVisible(True)
        self.img_status.setText("모델을 불러오는 중… (처음엔 오래 걸릴 수 있습니다)")
        self.img_worker = ImageGenWorker(
            prompt=prompt, model_path=model, negative=self.img_negative.text(), width=width, height=height,
            steps=steps, cfg=defaults["cfg"], seed=seed)
        self.img_worker.progress.connect(self.image_progress)
        self.img_worker.completed.connect(self.image_finished)
        self.img_worker.start()

    def image_progress(self, done: int, total: int) -> None:
        self.img_bar.setRange(0, max(total, 1))
        self.img_bar.setValue(done)
        self.img_status.setText(f"그리는 중 · {done}/{total} 단계")

    def image_finished(self, ok: bool, result: str) -> None:
        self.img_go.setEnabled(True)
        self.img_cancel.setVisible(False)
        self.img_bar.setVisible(False)
        if not ok:
            self.img_status.setText(result)
            return
        pixmap = QPixmap(result)
        if not pixmap.isNull():
            self.img_view.setPixmap(pixmap.scaled(
                640, 640, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self.img_view.setVisible(True)
        self.img_result_path = Path(result)
        self.img_result_save.setEnabled(True)
        self.refresh_image_history()
        self.img_status.setText("이미지가 저장됐어요. 라이브러리에서도 확인할 수 있습니다.")

    def models_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("Page")
        layout = self.centered_column(page)
        layout.setSpacing(0)
        header = QHBoxLayout()
        header.setContentsMargins(0, 6, 0, 10)
        header.setSpacing(12)
        title = QLabel("모델 관리")
        title.setObjectName("H2")
        header.addWidget(title)
        header.addStretch(1)
        self.model_summary = QLabel("")
        self.model_summary.setObjectName("Count")
        header.addWidget(self.model_summary)
        add = QPushButton("＋ 모델 추가")
        add.setObjectName("Add")
        add.clicked.connect(lambda checked=False: self.show_model_tab("add"))
        header.addWidget(add)
        layout.addLayout(header)

        tabs = QHBoxLayout()
        tabs.setContentsMargins(0, 2, 0, 12)
        tabs.setSpacing(4)
        self.model_section_group = QButtonGroup(self)
        self.model_section_buttons = {}
        self.model_filter = "all"
        for key, label in (("all", "모두"), ("installed", "설치됨"), ("chat", "대화"), ("image", "이미지 생성")):
            button = QPushButton(label)
            button.setObjectName("Tab")
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, k=key: self.show_model_tab(k))
            self.model_section_group.addButton(button)
            self.model_section_buttons[key] = button
            tabs.addWidget(button)
        self.model_section_buttons["all"].setChecked(True)
        tabs.addStretch(1)
        layout.addLayout(tabs)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.progress_text = QLabel("")
        self.progress_text.setObjectName("Muted")
        self.progress_text.setVisible(False)
        layout.addWidget(self.progress_text)

        self.model_section_stack = QStackedWidget()
        self.model_section_stack.setObjectName("ModelSections")
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("Messages")
        inner_layout = QVBoxLayout(inner)
        inner_layout.setContentsMargins(0, 0, 0, 24)
        self.card_grid = QGridLayout()
        self.card_grid.setSpacing(12)
        self.card_grid.setColumnStretch(0, 1)
        self.card_grid.setColumnStretch(1, 1)
        inner_layout.addLayout(self.card_grid)
        inner_layout.addStretch(1)
        area.setWidget(inner)
        self.model_section_stack.addWidget(area)

        installed_page = QWidget()
        installed_layout = QVBoxLayout(installed_page)
        installed_layout.setContentsMargins(0, 0, 0, 0)
        mine_card = QWidget()
        mine_box = QVBoxLayout(mine_card)
        mine_box.setContentsMargins(0, 0, 0, 0)
        mine_box.setSpacing(10)
        self.installed_grid = QGridLayout()
        self.installed_grid.setSpacing(12)
        self.installed_grid.setColumnStretch(0, 1)
        self.installed_grid.setColumnStretch(1, 1)
        mine_box.addLayout(self.installed_grid)
        self.recommend_label = QLabel("")
        self.recommend_label.setWordWrap(True)
        self.recommend_label.setVisible(False)
        mine_box.addWidget(self.recommend_label)
        self.model_list = QListWidget()
        self.model_list.setObjectName("InstalledModels")
        self.model_list.setMaximumHeight(360)
        self.model_list.setUniformItemSizes(True)
        self.model_list.itemDoubleClicked.connect(lambda item: self.use_model())
        self.model_list.setParent(mine_card)
        self.model_list.hide()  # 선택 상태 보관용. 화면에는 카드로 보여 준다.
        projector_row = QHBoxLayout()
        projector_label = QLabel("비전 인코더")
        projector_label.setObjectName("Muted")
        projector_row.addWidget(projector_label)
        self.projector_box = QComboBox()
        self.projector_box.addItem("사용 안 함", "")
        projector_row.addWidget(self.projector_box, 1)
        self.projector_box.currentIndexChanged.connect(self.projector_changed)
        self.delete_projector_button = QPushButton("인코더 삭제")
        self.delete_projector_button.setObjectName("Quiet")
        self.delete_projector_button.clicked.connect(self.delete_projector)
        projector_row.addWidget(self.delete_projector_button)
        self.projector_row = projector_row
        mine_box.addLayout(projector_row)
        self.connect_button = QPushButton("모델 실행", mine_card)
        self.connect_button.hide()
        self.connect_button.clicked.connect(self.connect_engine)
        self.engine_text = QLabel("")
        self.engine_text.setObjectName("Muted")
        self.engine_text.setWordWrap(True)
        mine_box.addWidget(self.engine_text)
        installed_layout.addWidget(mine_card)
        installed_layout.addStretch(1)
        self.model_section_stack.addWidget(installed_page)

        download_page = QWidget()
        download_layout = QVBoxLayout(download_page)
        download_layout.setContentsMargins(0, 0, 0, 0)
        get_box = QVBoxLayout()
        get_box.setSpacing(8)
        repo_row = QHBoxLayout()
        self.repo_input = QLineEdit()
        self.repo_input.setPlaceholderText("unsloth/Qwen3-1.7B-GGUF")
        self.repo_input.returnPressed.connect(self.submit_model_add)
        self.repo_input.textEdited.connect(lambda text: self.reset_model_add())
        repo_row.addWidget(self.repo_input, 1)
        self.find_models_button = QPushButton(download_page)  # 검색 중 상태 보관용(숨김)
        self.find_models_button.hide()
        get_box.addLayout(repo_row)
        self.search_results = QListWidget()
        self.search_results.setMaximumHeight(190)
        self.search_results.hide()
        self.search_results.itemClicked.connect(self.search_result_clicked)
        get_box.addWidget(self.search_results)
        self.repo_label = QLabel("")
        self.repo_label.setObjectName("Muted")
        self.repo_label.hide()
        get_box.addWidget(self.repo_label)
        file_row = QHBoxLayout()
        self.remote_files = QComboBox()
        self.remote_files.setMinimumWidth(200)
        self.remote_files.hide()
        file_row.addWidget(self.remote_files, 1)
        get_box.addLayout(file_row)
        download_layout.addLayout(get_box)
        self.model_add_overlay = QWidget(self.centralWidget())
        self.model_add_overlay.setObjectName("Overlay")
        self.model_add_overlay.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.model_add_overlay.hide()
        overlay_layout = QHBoxLayout(self.model_add_overlay)
        overlay_layout.setContentsMargins(20, 20, 20, 20)
        dialog_column = QVBoxLayout()
        dialog_column.setContentsMargins(0, 0, 0, 0)
        dialog_column.addStretch(1)
        dialog = QFrame()
        dialog.setObjectName("Dialog")
        dialog.setFixedWidth(440)
        dialog_column.addWidget(dialog)
        dialog_column.addStretch(1)
        overlay_layout.addStretch(1)
        overlay_layout.addLayout(dialog_column)
        overlay_layout.addStretch(1)

        dialog_body_layout = QVBoxLayout(dialog)
        dialog_body_layout.setContentsMargins(22, 20, 22, 18)
        dialog_body_layout.setSpacing(10)
        dialog_title = QLabel("모델 직접 추가")
        dialog_title.setObjectName("DialogTitle")
        dialog_body_layout.addWidget(dialog_title)
        description = QLabel("Hugging Face의 대화용 GGUF 모델 주소나 이름을 입력하세요.")
        description.setObjectName("Muted")
        description.setWordWrap(True)
        dialog_body_layout.addWidget(description)
        dialog_body_layout.addWidget(download_page)
        self.add_progress = QProgressBar()
        self.add_progress.setRange(0, 100)
        self.add_progress.setTextVisible(False)
        self.add_progress.hide()
        self.add_progress_text = QLabel("")
        self.add_progress_text.setObjectName("Muted")
        self.add_progress_text.setWordWrap(True)
        self.add_progress_text.hide()
        dialog_body_layout.addWidget(self.add_progress)
        dialog_body_layout.addWidget(self.add_progress_text)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("취소")
        cancel.setObjectName("Quiet")
        cancel.clicked.connect(lambda checked=False: self.close_model_add_dialog())
        buttons.addWidget(cancel)
        self.download_button = QPushButton("추가")
        self.download_button.setObjectName("Primary")
        self.download_button.clicked.connect(lambda checked=False: self.submit_model_add())
        buttons.addWidget(self.download_button)
        dialog_body_layout.addLayout(buttons)

        layout.addWidget(self.model_section_stack, 1)
        for button in page.findChildren(QPushButton):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pending_quant = None
        return page

    def settings_screen(self) -> QWidget:
        """웹의 설정 대화상자(dialog.mdl): 화면을 어둡게 덮고 가운데에 띄운다."""
        page = QWidget(self.centralWidget())
        page.setObjectName("Overlay")
        page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        page.hide()
        center = QHBoxLayout(page)
        center.setContentsMargins(20, 20, 20, 20)
        column = QVBoxLayout()
        dialog = QFrame()
        dialog.setObjectName("SettingsDialog")
        # 웹 설정 dialog.mdl의 최대 폭·높이와 동일한 콘텐츠 영역을 유지한다.
        dialog.setMaximumSize(780, 680)
        column.addStretch(1)
        column.addWidget(dialog, 100)
        column.addStretch(1)
        center.addStretch(1)
        center.addLayout(column, 100)
        center.addStretch(1)
        outer = QVBoxLayout(dialog)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)
        head = QFrame()
        head.setObjectName("DialogHead")
        head.setFixedHeight(62)
        head_row = QHBoxLayout(head)
        head_row.setContentsMargins(20, 0, 14, 0)
        title = QLabel("설정")
        title.setObjectName("DialogTitle")
        head_row.addWidget(title)
        head_row.addStretch(1)
        close = QPushButton("✕")
        close.setObjectName("Close")
        close.clicked.connect(lambda checked=False: self.close_settings())
        head_row.addWidget(close)
        outer.addWidget(head)

        body = QHBoxLayout()
        body.setSpacing(0)
        outer.addLayout(body, 1)
        rail = QFrame()
        rail.setObjectName("SettingsRail")
        rail.setFixedWidth(176)
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(10, 12, 10, 12)
        rail_layout.setSpacing(1)
        search = QLineEdit()
        search.setPlaceholderText("설정 찾기")
        search.textChanged.connect(
            lambda text: [b.setVisible(text.strip().lower() in b.text().lower()) for b in self.settings_nav])
        rail_layout.addWidget(search)
        rail_layout.addSpacing(6)
        self.settings_nav_group = QButtonGroup(self)
        self.settings_nav = []
        self.settings_stack = QStackedWidget()

        def add_settings_tab(label: str, page_widget: QWidget) -> None:
            page_widget.layout().setContentsMargins(14, 8, 14, 8)
            for frame in page_widget.findChildren(QFrame, "Card"):
                frame.setObjectName("Flat")
                frame.layout().setContentsMargins(0, 8, 0, 8)
                # 웹의 .fld: 위아래 12px, 항목마다 아래 구분선, 남는 높이로 벌어지지 않게
                frame.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
                box = frame.layout()
                box.setSpacing(0)
                for i in reversed(range(1, box.count())):
                    row = box.itemAt(i).layout()
                    if row is not None:
                        row.setContentsMargins(0, 12, 0, 12)
                        line = QFrame()
                        line.setObjectName("Line")
                        box.insertWidget(i + 1, line)
            page_widget.layout().setSpacing(16)
            for combo in page_widget.findChildren(QComboBox):
                combo.setMinimumWidth(0)
                combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            index = self.settings_stack.addWidget(page_widget)
            button = QPushButton("  " + label)
            button.setObjectName("SettingsNav")
            button.setCheckable(True)
            button.setFixedHeight(34)
            button.setIconSize(QSize(18, 18))
            if label == "정보":
                button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxInformation))
            button.clicked.connect(lambda checked=False, i=index: self.settings_stack.setCurrentIndex(i))
            self.settings_nav_group.addButton(button)
            self.settings_nav.append(button)
            rail_layout.addWidget(button)

        look_page = QWidget()
        look_layout = QVBoxLayout(look_page)
        look_layout.setContentsMargins(0, 0, 0, 0)
        look_layout.setSpacing(12)
        look_card, look_box = self.card("화면")
        self.theme_box = QComboBox()
        self.theme_box.setMinimumWidth(170)
        self.theme_box.addItem("다크", "dark")
        self.theme_box.addItem("라이트", "light")
        self.theme_box.setCurrentIndex(0 if self.theme == "dark" else 1)
        self.theme_box.currentIndexChanged.connect(self.change_theme)
        look_box.addLayout(self.setting_row("테마", self.theme_box))
        look_layout.addWidget(look_card)
        look_layout.addStretch(1)
        add_settings_tab("화면", look_page)

        perf_page = QWidget()
        perf_layout = QVBoxLayout(perf_page)
        perf_layout.setContentsMargins(0, 0, 0, 0)
        perf_layout.setSpacing(12)
        perf_card, perf_box = self.card("성능 및 모델")
        self.hw_label = QLabel("사양 확인 중…")
        self.hw_label.setWordWrap(True)
        self.hw_label.setObjectName("Muted")
        perf_box.addWidget(self.hw_label)
        self.ctx_box = QComboBox()
        for value in (4096, 8192, 16384, 32768):
            self.ctx_box.addItem(f"{value:,}", value)
        self.ctx_box.setCurrentIndex(max(0, self.ctx_box.findData(TUNING["ctx"])))
        self.tokens_box = QComboBox()
        for value in (512, 1024, 2048, 4096, 8192):
            self.tokens_box.addItem(f"{value:,}", value)
        self.tokens_box.setCurrentIndex(max(0, self.tokens_box.findData(TUNING["max_tokens"])))
        self.temp_box = QComboBox()
        for value, label in ((0.2, "0.2 · 정확하게"), (0.5, "0.5"), (0.7, "0.7 · 기본"), (1.0, "1.0 · 자유롭게")):
            self.temp_box.addItem(label, value)
        self.temp_box.setCurrentIndex(max(0, self.temp_box.findData(TUNING["temperature"])))
        for box in (self.ctx_box, self.tokens_box, self.temp_box):
            box.setMinimumWidth(170)
            box.currentIndexChanged.connect(lambda index=0: self.save_tuning())
        perf_box.addLayout(self.setting_row("컨텍스트 길이", self.ctx_box))
        perf_box.addLayout(self.setting_row("최대 답변 길이", self.tokens_box))
        perf_box.addLayout(self.setting_row("Temperature", self.temp_box))
        self.perf_note = QLabel("")
        self.perf_note.setObjectName("Muted")
        self.perf_note.setWordWrap(True)
        perf_box.addWidget(self.perf_note)
        self.bench_button = QPushButton("속도 측정")
        self.bench_button.setObjectName("Ghost")
        self.bench_button.clicked.connect(lambda checked=False: self.run_benchmark())
        perf_box.addLayout(self.setting_row("간단 속도 측정", self.bench_button))
        self.bench_result = QLabel("")
        self.bench_result.setObjectName("Muted")
        self.bench_result.setWordWrap(True)
        perf_box.addWidget(self.bench_result)
        perf_layout.addWidget(perf_card)
        perf_layout.addStretch(1)
        add_settings_tab("성능", perf_page)

        data_page = QWidget()
        data_layout = QVBoxLayout(data_page)
        data_layout.setContentsMargins(0, 0, 0, 0)
        data_layout.setSpacing(12)
        data_card, data_box = self.card("데이터 및 작업공간")
        data_box.addLayout(self.path_row("앱 데이터 위치", str(DATA)))
        data_box.addLayout(self.path_row("작업공간 위치", str(WORKSPACE)))
        import_project = QPushButton("프로젝트 폴더 가져오기")
        import_project.setObjectName("Ghost")
        import_project.clicked.connect(lambda checked=False: self.import_project_folder())
        data_box.addWidget(import_project, 0, Qt.AlignmentFlag.AlignLeft)
        data_layout.addWidget(data_card)

        backup_card, backup_box = self.card("대화 백업")
        for title, text, action in (("전체 대화를 파일 하나로 저장", "백업", self.backup_chats),
                                    ("백업 파일의 대화를 추가 (첨부·이미지 파일은 제외)", "복원", self.restore_chats)):
            button = QPushButton(text)
            button.setObjectName("Ghost")
            button.clicked.connect(lambda checked=False, run=action: run())
            backup_box.addLayout(self.setting_row(title, button))
        data_layout.addWidget(backup_card)

        danger_card, danger_box = self.card("초기화")
        reset = QPushButton("앱 데이터 전체 삭제")
        reset.setObjectName("Danger")
        reset.clicked.connect(lambda checked=False: self.reset_data())
        danger_box.addLayout(self.setting_row("대화·모델·설정 초기화", reset))
        data_layout.addWidget(danger_card)
        data_layout.addStretch(1)
        add_settings_tab("데이터", data_page)

        update_page = QWidget()
        update_layout = QVBoxLayout(update_page)
        update_card, update_box = self.card("정보")
        build = current_build()

        def add_info_item(label: str, value: str) -> None:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(7)
            name = QLabel(label)
            row.addWidget(name)
            row.addStretch(1)
            value_label = QLabel(value)
            value_label.setObjectName("InfoValue")
            row.addWidget(value_label)
            update_box.addLayout(row)

        add_info_item("Qt", "1.0.0")
        add_info_item("빌드 번호", str(build) if build else "개발 버전")
        self.update_button = QPushButton("업데이트 확인")
        self.update_button.setObjectName("Primary")
        self.update_button.clicked.connect(lambda checked=False: self.check_update())
        self.update_button.setEnabled(can_update())
        update_box.addLayout(self.setting_row("업데이트", self.update_button))
        self.update_bar = QProgressBar()
        self.update_bar.setTextVisible(False)
        self.update_bar.hide()
        update_box.addWidget(self.update_bar)
        self.update_text = QLabel("대화·모델·설정은 그대로 두고 앱 파일만 바꿉니다." if can_update()
                                  else "소스로 실행 중이에요. git pull 로 업데이트하세요.")
        self.update_text.setObjectName("Muted")
        self.update_text.setWordWrap(True)
        update_box.addWidget(self.update_text)
        update_layout.addWidget(update_card)
        update_layout.addStretch(1)
        add_settings_tab("정보", update_page)

        rail_layout.addStretch(1)
        body.addWidget(rail)
        body.addWidget(self.settings_stack, 1)
        self.settings_nav[0].setChecked(True)
        for button in page.findChildren(QPushButton):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        return page


    def check_update(self) -> None:
        self.update_button.setEnabled(False)
        self.update_text.setText("최신 빌드를 확인하고 있어요…")
        self.update_check = UpdateCheckWorker()
        self.update_check.completed.connect(self.update_checked)
        self.update_check.start()

    def update_checked(self, ok: bool, message: str, release) -> None:
        self.update_button.setEnabled(True)
        if not ok:
            self.update_text.setText(message)
            return
        if release["build"] <= current_build():
            self.update_text.setText("이미 최신 버전이에요.")
            return
        size = release["size"] / 1024 ** 2
        answer = QMessageBox.question(
            self, "업데이트", f"새 빌드 {release['build']} ({size:.0f}MB)를 받고 앱을 다시 시작할까요?")
        if answer != QMessageBox.StandardButton.Yes:
            self.update_text.setText(f"새 빌드 {release['build']}이 있어요.")
            return
        self.download_update(release)

    def check_update_on_start(self) -> None:
        """실행을 막지 않고 확인한다. 확인에 실패하면 조용히 넘어간다."""
        self.startup_check = UpdateCheckWorker()
        self.startup_check.completed.connect(self.startup_update_checked)
        self.startup_check.start()

    def startup_update_checked(self, ok: bool, message: str, release) -> None:
        if not ok or release["build"] <= current_build() or not self.update_button.isEnabled():
            return
        box = QMessageBox(QMessageBox.Icon.Question, "업데이트",
                          f"새 빌드 {release['build']} ({release['size'] / 1024 ** 2:.0f}MB)가 있어요.", parent=self)
        now = box.addButton("지금 업데이트", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("나중에", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is now:
            self.navigate("settings")  # 진행률이 보이는 정보 탭을 연다
            self.settings_nav[-1].click()
            self.download_update(release)

    def download_update(self, release: dict) -> None:
        self.update_button.setEnabled(False)
        self.update_bar.setValue(0)
        self.update_bar.show()
        self.update_text.setText("받는 중… 끝나면 앱이 다시 켜져요.")
        self.update_download = UpdateDownloadWorker(release)
        self.update_download.progress.connect(self.update_bar.setValue)
        self.update_download.completed.connect(self.update_downloaded)
        self.update_download.start()

    def update_downloaded(self, ok: bool, message: str) -> None:
        self.update_button.setEnabled(True)
        self.update_bar.hide()
        if not ok:
            self.update_text.setText(message)
            return
        try:
            launch_apply()
        except OSError as exc:
            self.update_text.setText(f"업데이트를 시작하지 못했습니다: {exc}")
            return
        self.update_download.wait(3000)
        if self.close():
            QApplication.quit()  # 다른 창이 남아 있어도 앱을 끝내야 파일을 바꿀 수 있다

    def close_settings(self) -> None:
        self.settings_page.hide()
        current = self.stack.currentWidget()
        for key, widget in (("chat", self.chat_page_widget), ("library", self.library_page_widget),
                            ("image", self.image_page), ("models", self.model_page)):
            if widget is current:
                self.nav_buttons[key].setChecked(True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "settings_page"):
            self.settings_page.setGeometry(self.centralWidget().rect())
        if hasattr(self, "model_add_overlay"):
            self.model_add_overlay.setGeometry(self.centralWidget().rect())

    def navigate(self, key: str) -> None:
        pages = {"chat": self.chat_page_widget, "library": self.library_page_widget, "image": self.image_page, "models": self.model_page, "connector": self.connector_page, "settings": self.settings_page}
        if hasattr(self, "model_add_overlay"):
            self.close_model_add_dialog()
        if key == "settings":
            self.nav_buttons[key].setChecked(True)
            self.settings_page.setGeometry(self.centralWidget().rect())
            self.settings_page.show()
            self.settings_page.raise_()
            return
        self.settings_page.hide()
        self.stack.setCurrentWidget(pages[key])
        self.nav_buttons[key].setChecked(True)
        if key == "image":
            self.refresh_image_models()
            self.refresh_image_history()
        elif key == "models":
            self.refresh_models()
        elif key == "library":
            self.refresh_library()
        elif key == "chat":
            self.update_welcome_hint()

    def apply_theme(self) -> None:
        app = QApplication.instance()
        app.setStyle("Fusion")
        theme = self.theme if self.theme in PALETTES else "dark"
        try:
            arrow = make_arrow_icon(theme)
        except OSError:
            arrow = ""
        colors = PALETTES[theme]
        palette = QPalette()
        for role, key in (
            (QPalette.ColorRole.Window, "bg"), (QPalette.ColorRole.Base, "surface2"),
            (QPalette.ColorRole.AlternateBase, "surface"), (QPalette.ColorRole.Button, "surface2"),
            (QPalette.ColorRole.WindowText, "text"), (QPalette.ColorRole.Text, "text"),
            (QPalette.ColorRole.ButtonText, "text"), (QPalette.ColorRole.ToolTipBase, "surface2"),
            (QPalette.ColorRole.ToolTipText, "text"), (QPalette.ColorRole.PlaceholderText, "muted"),
            (QPalette.ColorRole.Highlight, "accent"),
        ):
            palette.setColor(role, QColor(colors[key]))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
        app.setPalette(palette)
        app.setStyleSheet(build_qss(theme, arrow))
        for button, key in zip(self.settings_nav, ("look", "settings", "data", "info")):
            button.setIcon(nav_icon(key, colors["text"]))
        for key in ("image", "library", "models", "connector", "settings"):
            self.nav_buttons[key].setIcon(nav_icon(key, colors["muted"]))
        app.setFont(QFont("Pretendard", 10))
        self.setWindowIcon(make_app_icon(theme))
        style_title_bar(self, theme)

    def change_theme(self) -> None:
        self.theme = self.theme_box.currentData()
        self.real_db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", ("theme", self.theme))
        self.real_db.commit()
        self.apply_theme()

    def set_model(self, name: str) -> None:
        if name == self.model:
            return
        self.model = name
        if self.engine.is_running() and self.engine.model_path and self.engine.model_path.name != name:
            self.engine.stop()
            self.status.setText("○ 모델 변경 · 다시 실행 필요")
            self.engine_text.setText("모델이 변경되어 엔진이 중지됐습니다.")
        if self.chat_id:
            self.db.execute("UPDATE chats SET model=?,updated=? WHERE id=?", (name, time.time(), self.chat_id))
            self.db.commit()

    def refresh_models(self) -> None:
        local_models = list_local_models()
        local_projectors = list_local_projectors()
        if hasattr(self, "model_summary"):
            self.model_summary.setText(f"설치된 모델 {len(local_models)}개" if local_models else "설치된 모델 없음")
        previous = self.model
        selected_projector = self.projector_box.currentData() if hasattr(self, "projector_box") else ""
        self.model_list.clear()
        self.model_box.blockSignals(True)
        self.model_box.clear()
        for model_path in local_models:
            size_gb = model_path.stat().st_size / 1024 ** 3
            budget = model_budget_gb(self.hardware) if self.hardware else None
            fit = ""
            if budget:
                fit = "  ·  쾌적" if size_gb <= budget * 0.7 else ("  ·  여유 적음" if size_gb <= budget else "  ·  이 PC에는 무거워요")
            item = QListWidgetItem(f"{self.model_label(model_path.name)}\n{size_gb:.1f} GB{fit}")
            item.setData(Qt.ItemDataRole.UserRole, model_path.name)
            item.setToolTip(str(model_path))
            item.setSizeHint(QSize(0, 68))
            self.model_list.addItem(item)
            self.model_box.addItem(self.model_label(model_path.name), model_path.name)
        if previous and self.model_box.findData(previous) >= 0:
            self.model_box.setCurrentIndex(self.model_box.findData(previous))
        elif self.model_box.count():
            self.model_box.setCurrentIndex(0)
        self.model_box.blockSignals(False)
        self.model = self.model_box.currentData() or ""
        self.fit_model_box()
        self.fill_installed_cards()
        if hasattr(self, "projector_row"):
            for index in range(self.projector_row.count()):
                widget = self.projector_row.itemAt(index).widget()
                if widget:
                    widget.setVisible(bool(local_projectors))
        if hasattr(self, "projector_box"):
            self.projector_box.blockSignals(True)
            self.projector_box.clear()
            self.projector_box.addItem("사용 안 함", "")
            for projector in local_projectors:
                self.projector_box.addItem(projector.name, projector.name)
            if selected_projector and self.projector_box.findData(selected_projector) >= 0:
                self.projector_box.setCurrentIndex(self.projector_box.findData(selected_projector))
            self.projector_box.blockSignals(False)
        if not local_models:
            self.status.setText("○ 모델 미설치")
            self.engine_text.clear()
        elif self.engine.is_running():
            self.status.setText(f"● {self.engine.backend.upper()} 엔진 실행 중")
        else:
            self.status.setText(f"○ 모델 {len(local_models)}개 준비됨 · 비전 인코더 {len(local_projectors)}개")
        if hasattr(self, "card_grid"):
            self.rebuild_model_cards()

    def entry_fit(self, entry: dict) -> str:
        budget = model_budget_gb(self.hardware) if self.hardware else None
        if not budget:
            return ""
        return "ok" if entry["gb"] <= budget * 0.7 else ("low" if entry["gb"] <= budget else "bad")

    def saved_file_for(self, entry: dict) -> str:
        for path in list_local_models():
            if entry["key"] in re.sub(r"[^a-z0-9]", "", path.name.lower()):
                return path.name
        return ""

    def close_model_add_dialog(self) -> None:
        if hasattr(self, "model_add_overlay"):
            self.model_add_overlay.hide()

    def show_model_tab(self, key: str) -> None:
        if key == "add":
            self.model_add_overlay.setGeometry(self.centralWidget().rect())
            self.model_add_overlay.show()
            self.model_add_overlay.raise_()
            self.repo_input.setFocus()
            return
        self.model_section_buttons[key].setChecked(True)
        self.model_filter = key
        self.model_section_stack.setCurrentIndex(1 if key == "installed" else 0)
        if key != "installed":
            self.rebuild_model_cards()

    def image_card_clicked(self, entry: dict, saved: str) -> None:
        # 모델 관리 카드 클릭은 현재 탭을 유지한 채 이미지 모델 다운로드를 시작한다.
        if saved:
            self.show_progress_text(f"{entry['name']} 모델은 이미 설치되어 있습니다.")
            return
        self.image_model_download(entry["repo"])

    def rebuild_model_cards(self) -> None:
        while self.card_grid.count():
            item = self.card_grid.takeAt(0)
            widget = item.widget()
            if widget:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        row = 0

        def section(title: str, entries, image: bool) -> None:
            nonlocal row
            label = QLabel(title)
            label.setObjectName("Section")
            self.card_grid.addWidget(label, row, 0, 1, 2)
            row += 1
            fits = {entry["key"]: self.entry_fit(entry) for entry in entries}
            recommended = "" if image else next((e["key"] for e in reversed(entries) if fits[e["key"]] == "ok"), "")
            images = list_image_models() if image else []
            for index, entry in enumerate(entries):
                if image:
                    token = re.sub(r"[^a-z0-9]", "", entry["repo"].split("/")[-1].lower().replace("-gguf", ""))
                    saved = next((str(p) for p in images if token in re.sub(r"[^a-z0-9]", "", p.name.lower())), "")
                    card = ModelCard(lambda e=entry, f=saved: self.image_card_clicked(e, f))
                else:
                    saved = self.saved_file_for(entry)
                    card = ModelCard(lambda e=entry, f=saved: self.catalog_card_clicked(e, f))
                box = QVBoxLayout(card)
                box.setContentsMargins(16, 14, 16, 14)
                box.setSpacing(6)
                head = QHBoxLayout()
                head.setSpacing(8)
                name = QLabel(entry["name"])
                name.setObjectName("CardTitle")
                head.addWidget(name)
                badge = ("설치됨" if saved else "이 기기에선 어려움" if fits[entry["key"]] in ("low", "bad")
                         else "추천" if entry["key"] == recommended else "")
                if badge:
                    head.addWidget(make_tag(badge))
                head.addStretch(1)
                box.addLayout(head)
                size = f"{entry['gb']:.1f}GB" if entry["gb"] >= 1 else f"{entry['gb'] * 1000:.0f}MB"
                meta = QLabel(f"{size} · {entry['lang']}")
                meta.setObjectName("Muted")
                box.addWidget(meta)
                desc = QLabel(entry["desc"])
                desc.setObjectName("Desc")
                desc.setWordWrap(True)
                box.addWidget(desc)
                # 카드 안의 제목·설명 라벨을 눌러도 카드 클릭 이벤트가 부모까지 전달되게 한다.
                for child in card.findChildren(QWidget):
                    child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                self.card_grid.addWidget(card, row + index // 2, index % 2)
            row += (len(entries) + 1) // 2

        if self.model_filter in ("all", "chat"):
            section("대화", MODEL_CATALOG, False)
        if self.model_filter in ("all", "image"):
            section("이미지 생성", IMAGE_CATALOG, True)

    def catalog_card_clicked(self, entry: dict, saved_file: str) -> None:
        if saved_file:
            self.model_box.setCurrentIndex(self.model_box.findData(saved_file))
            self.navigate("chat")
            self.connect_engine()
            return
        if self.download_worker and self.download_worker.isRunning():
            QMessageBox.information(self, "모델 다운로드", "이미 다운로드 중이에요. 끝난 뒤 다시 눌러 주세요.")
            return
        if self.entry_fit(entry) in ("low", "bad"):
            answer = QMessageBox.question(
                self, "모델 다운로드", "이 컴퓨터에서는 실행이 어려울 수 있어요. 그래도 받을까요?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.pending_quant = entry["quant"]
        self.current_repo = entry["repo"]
        self.show_progress_text(f"{entry['name']} 파일 정보를 확인하고 있어요…")
        self.fetch_model_catalog()

    def submit_model_add(self) -> None:
        """'추가' 버튼: 파일 목록이 있으면 받고, 없으면 먼저 찾는다."""
        if self.remote_files.count() and not self.remote_files.isHidden():
            self.download_model()
        else:
            self.search_models()

    def reset_model_add(self) -> None:
        self.current_repo = ""
        self.remote_files.clear()
        for widget in (self.remote_files, self.repo_label, self.search_results):
            widget.hide()

    def search_models(self) -> None:
        text = self.repo_input.text().strip()
        if not text:
            return
        repo = parse_repo_input(text)
        if repo:
            self.search_results.hide()
            self.current_repo = repo
            self.fetch_model_catalog()
            return
        if self.search_worker and self.search_worker.isRunning():
            return
        self.find_models_button.setEnabled(False)
        self.show_progress_text("Hugging Face에서 모델을 검색하고 있어요…")
        self.search_worker = HuggingFaceSearchWorker(text)
        self.search_worker.completed.connect(self.search_done)
        self.search_worker.start()

    def search_done(self, ok: bool, message: str, results: list) -> None:
        self.find_models_button.setEnabled(True)
        self.show_progress_text(message)
        self.search_results.clear()
        if not ok:
            self.search_results.hide()
            return
        for row in results:
            downloads = row["downloads"]
            shown = f"{downloads / 1_000_000:.1f}M" if downloads >= 1_000_000 else (f"{downloads / 1000:.0f}K" if downloads >= 1000 else str(downloads))
            item = QListWidgetItem(f"{row['id']}\n↓ {shown}  ·  ♥ {row['likes']}")
            item.setData(Qt.ItemDataRole.UserRole, row["id"])
            self.search_results.addItem(item)
        self.search_results.show()

    def search_result_clicked(self, item: QListWidgetItem) -> None:
        self.current_repo = item.data(Qt.ItemDataRole.UserRole)
        self.fetch_model_catalog()

    def fetch_model_catalog(self) -> None:
        repo = self.current_repo or self.repo_input.text().strip()
        self.repo_label.setText(f"선택한 모델: {repo}")
        self.repo_label.show()
        self.remote_files.clear()
        self.remote_files.hide()
        if self.catalog_worker and self.catalog_worker.isRunning():
            return
        self.find_models_button.setEnabled(False)
        self.show_progress_text("Hugging Face 모델 목록을 확인하고 있습니다…")
        self.catalog_worker = HuggingFaceCatalogWorker(repo)
        self.catalog_worker.completed.connect(self.catalog_loaded)
        self.catalog_worker.start()

    def catalog_loaded(self, ok: bool, message: str, files: list) -> None:
        self.find_models_button.setEnabled(True)
        self.remote_files.clear()
        self.remote_files.setVisible(ok and bool(files))
        budget = model_budget_gb(self.hardware) if self.hardware else None
        best_index = -1
        if ok:
            for item in files:
                size = item.get("size")
                is_projector = "mmproj" in item["name"].lower()
                suffix = ""
                if isinstance(size, int):
                    size_gb = size / (1024 ** 3)
                    suffix = f" · {size_gb:.2f} GB"
                    if budget and not is_projector:
                        suffix += " · 쾌적" if size_gb <= budget * 0.7 else (" · 여유 적음" if size_gb <= budget else " · 이 PC에는 무거움")
                kind = "비전 인코더" if is_projector else "모델"
                self.remote_files.addItem(f"[{kind}] {item['name']}{suffix}", item["name"])
                if not is_projector and isinstance(size, int):
                    fits = (not budget) or size / (1024 ** 3) <= budget * 0.7
                    lower = item["name"].lower()
                    if fits and "q4_k_m" in lower:
                        best_index = self.remote_files.count() - 1
                    elif fits and best_index < 0 and ("q4" in lower or "q5" in lower):
                        best_index = self.remote_files.count() - 1
            if best_index >= 0:
                self.remote_files.setCurrentIndex(best_index)
        self.show_progress_text(message + (" 이 PC에 맞는 파일을 미리 골라 뒀어요." if best_index >= 0 else ""))
        quant, self.pending_quant = self.pending_quant, None
        if ok and quant:
            for index in range(self.remote_files.count()):
                name = self.remote_files.itemData(index)
                if quant.lower() in name.lower() and "mmproj" not in name.lower():
                    self.remote_files.setCurrentIndex(index)
                    self.download_model()
                    return
            QMessageBox.information(self, "모델 다운로드", "알맞은 파일을 찾지 못했어요. '＋ 모델 추가'에서 파일을 골라 주세요.")
        elif not ok:
            QMessageBox.warning(self, "모델 목록", message)

    def download_model(self) -> None:
        repo = self.current_repo or self.repo_input.text().strip()
        filename = self.remote_files.currentData()
        if not filename:
            QMessageBox.information(self, "모델 다운로드", "먼저 모델 목록을 불러오고 GGUF 파일을 선택하세요.")
            return
        if self.download_worker and self.download_worker.isRunning():
            return
        self.download_button.setEnabled(False)
        progress, _ = self.model_progress_widgets()
        progress.setVisible(True)
        progress.setValue(0)
        self.show_progress_text("다운로드를 준비하고 있습니다…")
        self.download_worker = ModelDownloadWorker(repo, filename)
        self.download_worker.progress.connect(self.download_progress)
        self.download_worker.completed.connect(self.download_finished)
        self.download_worker.start()

    def model_progress_widgets(self):
        """모델 추가 팝업이 열려 있으면 팝업 안의 진행 표시를 사용한다."""
        if getattr(self, "model_add_overlay", None) is not None and self.model_add_overlay.isVisible():
            return self.add_progress, self.add_progress_text
        return self.progress, self.progress_text

    def show_progress_text(self, text: str) -> None:
        """진행 안내는 할 말이 있을 때만 보인다 (평소엔 숨김)."""
        _, label = self.model_progress_widgets()
        label.setText(text)
        label.setVisible(bool(text))

    def download_progress(self, percent: int, message: str) -> None:
        progress, _ = self.model_progress_widgets()
        progress.setVisible(True)
        if percent < 0:
            progress.setRange(0, 0)
        else:
            progress.setRange(0, 100)
            progress.setValue(percent)
        self.show_progress_text(message)

    def download_finished(self, ok: bool, message: str, path: str) -> None:
        self.download_button.setEnabled(True)
        progress, _ = self.model_progress_widgets()
        QTimer.singleShot(1500, lambda p=progress: p.setVisible(False))
        progress.setRange(0, 100)
        if ok:
            progress.setValue(100)
            self.show_progress_text(message)
            self.refresh_models()
        else:
            self.show_progress_text(message)
            QMessageBox.warning(self, "모델 다운로드", message)

    def fill_installed_cards(self) -> None:
        while self.installed_grid.count():
            widget = self.installed_grid.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        if not self.model_list.count():
            empty = QLabel("설치된 모델이 없어요. '모두' 탭에서 받아 주세요.")
            empty.setObjectName("Muted")
            self.installed_grid.addWidget(empty, 0, 0, 1, 2)
        for row in range(self.model_list.count()):
            name, _, meta = self.model_list.item(row).text().partition("\n")
            card = QFrame()
            card.setObjectName("ModelCard")
            box = QVBoxLayout(card)
            box.setContentsMargins(16, 14, 16, 12)
            box.setSpacing(6)
            head = QHBoxLayout()
            title = QLabel(name)
            title.setObjectName("CardTitle")
            head.addWidget(title)
            head.addWidget(make_tag("설치됨"))
            head.addStretch(1)
            box.addLayout(head)
            detail = QLabel(meta)
            detail.setObjectName("Muted")
            box.addWidget(detail)
            actions = QHBoxLayout()
            actions.addStretch(1)
            for label, callback in (("사용", self.run_installed), ("삭제", self.delete_model)):
                button = QPushButton(label)
                button.setObjectName("Quiet")
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(lambda checked=False, index=row, run=callback:
                                       (self.model_list.setCurrentRow(index), run()))
                actions.addWidget(button)
            box.addLayout(actions)
            self.installed_grid.addWidget(card, row // 2, row % 2)

    def run_installed(self) -> None:
        self.use_model()
        self.connect_engine()

    def use_model(self) -> None:
        item = self.model_list.currentItem()
        if item:
            self.model_box.setCurrentIndex(self.model_box.findData(item.data(Qt.ItemDataRole.UserRole)))
            self.navigate("chat")

    def delete_model(self) -> None:
        item = self.model_list.currentItem()
        if not item:
            return
        if self.download_worker and self.download_worker.isRunning():
            QMessageBox.information(self, "모델 삭제", "모델 다운로드가 진행 중입니다. 완료하거나 취소한 뒤 다시 시도하세요.")
            return
        if self.engine_worker and self.engine_worker.isRunning():
            QMessageBox.information(self, "모델 삭제", "엔진 시작 작업이 진행 중입니다. 완료된 뒤 다시 시도하세요.")
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        target = MODEL_DIR / name
        try:
            if target.resolve().parent != MODEL_DIR.resolve() or target.is_symlink():
                raise ValueError("앱 모델 폴더 바로 아래의 일반 파일만 삭제할 수 있습니다.")
        except OSError as exc:
            QMessageBox.warning(self, "모델 삭제", str(exc))
            return
        answer = QMessageBox.question(
            self, "모델 삭제", f"앱 내부에 저장된 {name} 모델을 삭제할까요?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            if self.engine.model_path and self.engine.model_path.name == name:
                self.engine.stop()
            target.unlink()
            if self.model == name:
                self.model = ""
            self.refresh_models()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "모델 삭제", str(exc))

    def projector_changed(self) -> None:
        selected = self.projector_box.currentData() if hasattr(self, "projector_box") else ""
        if self.engine.is_running():
            current = self.engine.projector_path.name if self.engine.projector_path else ""
            if current != selected:
                self.engine.stop()
                self.status.setText("○ 비전 인코더 변경 · 다시 실행 필요")

    def connect_engine(self) -> None:
        if not self.model:
            QMessageBox.information(self, "실행 엔진", "먼저 GGUF 모델을 다운로드하고 선택하세요.")
            return
        if self.engine_worker and self.engine_worker.isRunning():
            return
        model_path = MODEL_DIR / self.model
        projector_name = self.projector_box.currentData() or ""
        projector_path = MODEL_DIR / projector_name if projector_name else None
        self.connect_button.setEnabled(False)
        self.engine_text.setText("GPU 가속과 모델·비전 인코더를 준비하고 있습니다…")
        self.engine_worker = EngineStartWorker(self.engine, model_path, projector_path)
        self.engine_worker.completed.connect(self.engine_started)
        self.engine_worker.start()

    def engine_started(self, ok: bool, message: str) -> None:
        self.connect_button.setEnabled(True)
        self.engine_text.setText(message)
        pending = getattr(self, "send_after_start", False)
        self.send_after_start = False
        if ok:
            self.status.setText(f"● {self.engine.backend.upper()} 엔진 실행 중")
            self.navigate("chat")
            if pending and self.input.toPlainText().strip():
                QTimer.singleShot(0, self.send_message)
        else:
            self.status.setText("○ 엔진 시작 실패")
            QMessageBox.warning(self, "실행 엔진", message)

    def show_attach_menu(self) -> None:
        # Windows의 각진 기본 그림자를 끄고, 안쪽 패널에 웹처럼 둥근 배경과 부드러운 그림자를 그린다.
        menu = QWidget(self, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                       | Qt.WindowType.NoDropShadowWindowHint)
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        margin = 24
        holder = QVBoxLayout(menu)
        holder.setContentsMargins(margin, margin, margin, margin)
        panel = QFrame()
        panel.setObjectName("PlusMenu")
        shadow = QGraphicsDropShadowEffect(panel)
        shadow.setBlurRadius(30)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 90))
        panel.setGraphicsEffect(shadow)
        holder.addWidget(panel)
        box = QVBoxLayout(panel)
        box.setContentsMargins(6, 6, 6, 6)
        box.setSpacing(1)
        agent_on = self.agent_mode.isChecked()
        for key, title, note, action in (
            ("file", "파일 첨부", "이미지·문서를 대화에 넣기", self.attach_image),
            ("screen", "화면 캡처", "영역을 골라 첨부", self.capture_screen),
            ("agent", "태스크 모드" + ("  ✓" if agent_on else ""), "여러 단계로 작업하고 진행 상황 표시",
             lambda: self.agent_mode.setChecked(not agent_on)),
        ):
            button = QPushButton()
            button.setObjectName("PlusItem")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            row = QHBoxLayout(button)
            row.setContentsMargins(10, 4, 10, 4)
            row.setSpacing(12)
            icon = QLabel()
            icon.setPixmap(nav_icon(key, "#8b8f98").pixmap(18, 18))
            row.addWidget(icon)
            text = QVBoxLayout()
            text.setSpacing(0)
            for value, name in ((title, "PlusTitle"), (note, "PlusSub")):
                label = QLabel(value)
                label.setObjectName(name)
                text.addWidget(label)
            row.addLayout(text, 1)
            button.clicked.connect(lambda checked=False, run=action: (menu.close(), run()))
            box.addWidget(button)
        menu.setFixedWidth(280 + margin * 2)
        menu.adjustSize()
        menu.move(self.attach_button.mapToGlobal(QPoint(-margin, -menu.sizeHint().height() + margin - 14)))
        menu.show()

    def use_example(self, text: str) -> None:
        # 그림·파일을 만드는 예시는 도구가 필요해 태스크 모드를 켠다
        self.agent_mode.setChecked("다듬어" not in text)
        self.input.setPlainText(text)
        self.input.moveCursor(QTextCursor.MoveOperation.End)
        self.input.setFocus()

    def attach_image(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "파일 첨부", "", "모든 파일 (*)")
        for path in paths:
            try:
                if Path(path).suffix.lower() in ATTACH_IMAGE_SUFFIXES:
                    stored = import_image(path)
                else:
                    stored = import_text_file(path)
                self.pending_attachments.append(stored)
            except Exception as exc:
                QMessageBox.warning(self, "파일 첨부", f"{Path(path).name}: {exc}")
        self.update_attachment_info()

    def capture_screen(self) -> None:
        if self.capture_overlay is not None:
            return
        self.capture_overlay = ScreenCaptureOverlay()
        self.capture_overlay.captured.connect(self.screen_captured)
        self.capture_overlay.cancelled.connect(self.capture_cancelled)
        self.capture_overlay.destroyed.connect(lambda: setattr(self, "capture_overlay", None))
        self.capture_overlay.show()
        self.capture_overlay.raise_()
        self.capture_overlay.activateWindow()

    def screen_captured(self, path: str) -> None:
        self.pending_attachments.append(Path(path))
        self.update_attachment_info()
        self.status.setText("화면 캡처가 앱 내부 첨부 폴더에 저장됐습니다.")

    def capture_cancelled(self) -> None:
        self.status.setText("화면 캡처가 취소됐습니다.")

    def clear_pending_attachments(self) -> None:
        for path in self.pending_attachments:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        self.pending_attachments.clear()
        self.update_attachment_info()

    def update_attachment_info(self) -> None:
        names = [path.name for path in self.pending_attachments]
        if names:
            self.attachment_info.setText(f"📎 {names[0]}" if len(names) == 1 else f"📎 {len(names)}개 첨부됨")
        self.attachment_info.setVisible(bool(names))
        self.clear_attachments_button.setVisible(bool(names))

    def delete_projector(self) -> None:
        name = self.projector_box.currentData() or ""
        if not name:
            QMessageBox.information(self, "비전 인코더", "삭제할 인코더를 선택하세요.")
            return
        if self.download_worker and self.download_worker.isRunning():
            QMessageBox.information(self, "비전 인코더", "모델 다운로드가 진행 중입니다. 완료하거나 취소한 뒤 다시 시도하세요.")
            return
        if self.engine_worker and self.engine_worker.isRunning():
            QMessageBox.information(self, "비전 인코더", "엔진 시작 작업이 진행 중입니다. 완료된 뒤 다시 시도하세요.")
            return
        answer = QMessageBox.question(
            self, "비전 인코더 삭제", f"앱 내부의 {name} 파일을 삭제할까요?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        target = MODEL_DIR / name
        try:
            if target.resolve().parent != MODEL_DIR.resolve() or target.is_symlink():
                raise ValueError("앱 모델 폴더 바로 아래의 일반 파일만 삭제할 수 있습니다.")
            if self.engine.projector_path and self.engine.projector_path.name == name:
                self.engine.stop()
            target.unlink()
            self.refresh_models()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "비전 인코더 삭제", str(exc))

    def load_chat_messages(self, chat_id: int) -> list[dict]:
        loaded = []
        rows = self.db.execute(
            "SELECT id,role,content,timeline FROM messages WHERE chat_id=? ORDER BY id", (chat_id,)
        ).fetchall()
        for row in rows:
            attachments = self.db.execute(
                "SELECT file_path FROM message_attachments WHERE message_id=? ORDER BY id",
                (row["id"],),
            ).fetchall()
            images = []
            extra = []
            for attachment in attachments:
                path = Path(attachment["file_path"]).resolve()
                try:
                    path.relative_to((DATA / "attachments").resolve())
                    if path.is_file():
                        if path.suffix.lower() in ATTACH_IMAGE_SUFFIXES:
                            images.append(str(path))
                        else:
                            extra.append(attachment_text(path))
                except (ValueError, OSError):
                    continue
            try:
                steps = json.loads(row["timeline"] or "{}").get("steps", [])
            except ValueError:
                steps = []
            loaded.append({"role": row["role"], "content": "\n\n".join([row["content"], *extra]), "images": images,
                           "steps": steps})
        return loaded

    def clear_messages(self) -> None:
        while self.messages.count():
            item = self.messages.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.messages.addStretch(1)
        self.set_empty_chat(True)
        self.user_count = 0
        self.regen_button = None

    def rewind(self, turn: int, resend: bool = False) -> None:
        """turn 번째 질문부터 지우고 입력창에 되돌린다. resend 면 바로 다시 보낸다."""
        if not self.chat_id or (self.worker and self.worker.isRunning()):
            return
        message = self.db.execute(
            "SELECT id,content FROM messages WHERE chat_id=? AND role='user' ORDER BY id LIMIT 1 OFFSET ?",
            (self.chat_id, turn)).fetchone()
        if not message:
            return
        files = [Path(row["file_path"]) for row in self.db.execute(
            "SELECT file_path FROM message_attachments WHERE message_id=? ORDER BY id", (message["id"],))]
        self.db.execute("DELETE FROM message_attachments WHERE message_id IN "
                        "(SELECT id FROM messages WHERE chat_id=? AND id>=?)", (self.chat_id, message["id"]))
        self.db.execute("DELETE FROM messages WHERE chat_id=? AND id>=?", (self.chat_id, message["id"]))
        self.db.commit()
        current = self.db.execute("SELECT id FROM chats WHERE id=?", (self.chat_id,)).fetchone()
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, current["id"])
        self.open_chat(item)
        self.pending_attachments = [path for path in files if path.is_file()]
        self.update_attachment_info()
        self.input.setPlainText(message["content"])
        self.input.setFocus()
        if resend:
            self.send_message()

    def show_welcome(self) -> None:
        self.clear_messages()
        self.welcome_title.setText("👻 시크릿 채팅 · 기록을 남기지 않아요" if self.secret else "무엇을 도와드릴까요?")
        self.update_welcome_hint()

    def update_welcome_hint(self) -> None:
        if self.engine.is_running():
            self.welcome_hint.setText("")
        else:
            if self.model:
                self.welcome_hint.setText("메시지를 보내면 선택한 모델이 자동으로 켜져요")
            else:
                self.welcome_hint.setText('받은 모델이 없어요  ·  <a href="models" style="color:#6b8cff;">모델 받으러 가기</a>')

    def bubble(self, role: str, text: str, attachments: list[str] | None = None,
               created: float | None = None) -> QLabel:
        self.set_empty_chat(False)
        is_user = role == "user"
        frame = QFrame()
        frame.setObjectName("BubbleUser" if is_user else "BubbleAssistant")
        frame_layout = QVBoxLayout(frame)
        frame_layout.setSpacing(6)
        label = RichMessageLabel(text, on_accent=is_user)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        frame_layout.addWidget(label)
        for name in attachments or []:
            attachment_label = QLabel(f"📎 {name}")
            attachment_label.setObjectName("Muted")
            frame_layout.addWidget(attachment_label)
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        if is_user:
            frame_layout.setContentsMargins(16, 10, 16, 10)
            font = QFont("Pretendard")
            font.setPixelSize(15)
            metrics = QFontMetrics(font)
            longest = max((metrics.horizontalAdvance(line) for line in text.split("\n")), default=0)
            if attachments:
                longest = max(longest, *(metrics.horizontalAdvance(f"📎 {name}") for name in attachments))
            wanted = max(48, min(623, longest + 42))  # 글 길이에 맞추고 본문 폭의 82%까지
            frame.setMaximumWidth(wanted)
            frame.setMinimumWidth(min(wanted, 240))  # 창이 좁아지면 줄어든다
            frame.setMinimumHeight(42)  # 낮으면 Qt 가 둥근 모서리를 그리지 않는다
            row_layout.addStretch(1)
            row_layout.addWidget(frame, 1000)
            self.user_count += 1
        else:
            frame_layout.setContentsMargins(2, 2, 2, 2)
            row_layout.addWidget(frame, 1)
        # 웹처럼 말풍선 밖 아래에: 질문은 시간·편집·복사(오른쪽), 답변은 복사·다시 생성·시간(왼쪽)
        turn = max(0, self.user_count - 1)
        stamp = time.localtime(created or time.time())
        when = QLabel(f"{'오전' if stamp.tm_hour < 12 else '오후'} {stamp.tm_hour % 12 or 12}:{stamp.tm_min:02d}")
        when.setObjectName("Time")

        def action(key: str, tip: str, run) -> QPushButton:
            button = QPushButton()
            button.setObjectName("Copy")
            button.setIcon(nav_icon(key, "#8b8f98"))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(tip)
            button.clicked.connect(lambda checked=False: run())
            return button

        actions = QHBoxLayout()
        actions.setSpacing(2)
        copy = action("copy", "복사", lambda: QApplication.clipboard().setText(label.raw_text))
        if is_user:
            actions.addStretch(1)
            actions.addWidget(when)
            actions.addWidget(action("edit", "편집", lambda: self.rewind(turn)))
            actions.addWidget(copy)
        else:
            if self.regen_button is not None:
                self.regen_button.hide()
            self.regen_button = action("regen", "다시 생성", lambda: self.rewind(turn, resend=True))
            actions.addWidget(copy)
            actions.addWidget(self.regen_button)
            actions.addWidget(when)
            actions.addStretch(1)
        group = QWidget()
        column = QVBoxLayout(group)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        column.addWidget(row)
        label.action_bar = QWidget()
        label.action_bar.setLayout(actions)
        actions.setContentsMargins(0, 0, 0, 0)
        column.addWidget(label.action_bar)
        self.messages.insertWidget(max(0, self.messages.count() - 1), group)
        self.scroll_to_bottom()
        return label

    def refresh_chats(self) -> None:
        self.chat_more.hide()
        self.history.clear()
        query = self.history_search.text().strip() if hasattr(self, "history_search") else ""
        if query:
            rows = self.real_db.execute(
                "SELECT id,title,pin,folder FROM chats WHERE title LIKE ? ESCAPE '\\' ORDER BY pin DESC, CASE WHEN pin THEN '' ELSE folder END, updated DESC LIMIT 100",
                ("%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",),
            ).fetchall()
        else:
            rows = self.real_db.execute("SELECT id,title,pin,folder FROM chats ORDER BY pin DESC, CASE WHEN pin THEN '' ELSE folder END, updated DESC LIMIT 100").fetchall()
        folder = ""
        for chat in rows:
            if not chat["pin"] and chat["folder"] != folder:
                folder = chat["folder"]
                header = QListWidgetItem(f"📁 {folder}")
                header.setFlags(Qt.ItemFlag.NoItemFlags)
                self.history.addItem(header)
            item = QListWidgetItem(("📌 " if chat["pin"] else "") + chat["title"])
            item.setData(Qt.ItemDataRole.UserRole, chat["id"])
            self.history.addItem(item)
        if query and not self.history.count():
            empty = QListWidgetItem("검색 결과가 없어요")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.history.addItem(empty)
        # 검색창은 대화가 많아졌을 때만 보인다
        self.history_search.setVisible(bool(query) or len(rows) >= 8)

    def paint_secret_button(self) -> None:
        color = "#4f6ef0" if self.secret else "#8b8f98"
        pixmap = QPixmap(36, 36)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        QSvgRenderer(QByteArray(SECRET_SVG.replace("currentColor", color).encode())).render(painter)
        painter.end()
        self.secret_button.setIcon(QIcon(pixmap))
        self.secret_button.setIconSize(QSize(18, 18))

    def toggle_secret(self) -> None:
        """빈 채팅에서만 켜고 끈다. 켜 있는 동안의 대화는 메모리 DB에만 쓴다."""
        if self.worker and self.worker.isRunning():
            return
        if self.secret:
            if not self.db.execute("SELECT 1 FROM messages WHERE chat_id=?", (self.chat_id,)).fetchone():
                self.leave_secret()
            return
        if self.chat_id and self.db.execute("SELECT 1 FROM messages WHERE chat_id=?", (self.chat_id,)).fetchone():
            return
        memory = sqlite3.connect(":memory:", check_same_thread=False)
        memory.row_factory = sqlite3.Row
        self.real_db.backup(memory)
        memory.execute("PRAGMA foreign_keys=ON")
        now = time.time()
        cursor = memory.execute("INSERT INTO chats(title,model,created,updated) VALUES(?,?,?,?)",
                                ("시크릿 채팅", self.model, now, now))
        memory.commit()
        folder = DATA / "attachments"
        self.secret_files = set(folder.glob("*")) if folder.is_dir() else set()
        self.db, self.secret, self.chat_id = memory, True, cursor.lastrowid
        self.pending_attachments.clear()
        self.update_attachment_info()
        self.chat_title.setText("시크릿 채팅")
        self.history.clearSelection()
        self.paint_secret_button()
        self.show_welcome()

    def leave_secret(self) -> None:
        if not self.secret:
            return
        self.detach_worker()
        self.db.close()
        self.db, self.secret, self.chat_id = self.real_db, False, None
        folder = DATA / "attachments"
        if folder.is_dir():
            for path in set(folder.glob("*")) - self.secret_files:
                try:
                    path.unlink()
                except OSError:
                    pass
        self.pending_attachments.clear()
        self.update_attachment_info()
        self.chat_title.setText("새 채팅")
        self.paint_secret_button()
        self.show_welcome()

    def new_chat_shortcut(self) -> None:
        self.navigate("chat")
        self.new_chat()
        self.input.setFocus()

    def focus_input_shortcut(self) -> None:
        self.navigate("chat")
        self.input.setFocus()

    def escape_shortcut(self) -> None:
        if not self.settings_page.isHidden():
            self.close_settings()
            return
        if self.worker and self.worker.isRunning():
            self.stop_chat()

    def new_chat(self) -> None:
        self.leave_secret()
        self.detach_worker()
        now = time.time()
        cursor = self.db.execute(
            "INSERT INTO chats(title,model,created,updated) VALUES(?,?,?,?)",
            ("새 채팅", self.model, now, now),
        )
        self.db.commit()
        self.chat_id = cursor.lastrowid
        self.chat_title.setText("새 채팅")
        self.show_welcome()
        self.refresh_chats()
        self.navigate("chat")

    def open_chat(self, item: QListWidgetItem) -> None:
        if item.data(Qt.ItemDataRole.UserRole) is None:
            return
        chat_id = item.data(Qt.ItemDataRole.UserRole)
        self.leave_secret()
        self.detach_worker()
        self.chat_id = chat_id
        chat = self.db.execute("SELECT * FROM chats WHERE id=?", (self.chat_id,)).fetchone()
        if not chat:
            return
        self.chat_title.setText(chat["title"])
        if chat["model"]:
            index = self.model_box.findData(chat["model"])
            if index >= 0:
                self.model_box.setCurrentIndex(index)
        self.clear_messages()
        rows = self.db.execute(
            "SELECT id,role,content,created,timeline FROM messages WHERE chat_id=? ORDER BY id", (self.chat_id,)
        ).fetchall()
        for message in rows:
            names = [
                Path(item["file_path"]).name
                for item in self.db.execute(
                    "SELECT file_path FROM message_attachments WHERE message_id=? ORDER BY id",
                    (message["id"],),
                ).fetchall()
            ]
            label = self.bubble(message["role"], message["content"], names, message["created"])
            if message["timeline"]:
                saved = json.loads(message["timeline"])
                timeline = TaskTimeline()
                label.parentWidget().layout().insertWidget(0, timeline)
                timeline.restore(saved["title"], saved["steps"])
                self.show_task_answer(label, message["content"], saved["images"])
        self.navigate("chat")

    def show_chat_more(self, item: QListWidgetItem) -> None:
        if item.data(Qt.ItemDataRole.UserRole) is None:
            return
        rect = self.history.visualItemRect(item)
        self.chat_more.setGeometry(rect.right() - 32, rect.center().y() - 13, 28, 26)
        self.chat_more.show()

    def chat_menu(self, pos) -> None:
        item = self.history.itemAt(pos)
        chat_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        if chat_id is None:
            return
        self.leave_secret()
        chat = self.db.execute("SELECT * FROM chats WHERE id=?", (chat_id,)).fetchone()
        if not chat:
            return
        title = chat["title"]
        menu = QMenu(self)
        rename = menu.addAction("이름 바꾸기")
        pin = menu.addAction("고정 해제" if chat["pin"] else "맨 위에 고정")
        copy = menu.addAction("복제")
        move = menu.addAction(f"폴더 바꾸기 · {chat['folder']}" if chat["folder"] else "폴더로 이동")
        export = menu.addAction("마크다운으로 내보내기")
        menu.addSeparator()
        delete = menu.addAction("삭제")
        chosen = menu.exec(self.history.viewport().mapToGlobal(pos))
        if chosen == delete:
            self.delete_chat(chat_id)
            return
        if chosen == rename:
            name, ok = QInputDialog.getText(self, "이름 바꾸기", "채팅 이름", text=title)
            if ok and name.strip():
                self.db.execute("UPDATE chats SET title=? WHERE id=?", (name.strip(), chat_id))
                if chat_id == self.chat_id:
                    self.chat_title.setText(name.strip())
        elif chosen == pin:
            self.db.execute("UPDATE chats SET pin=? WHERE id=?", (0 if chat["pin"] else 1, chat_id))
        elif chosen == copy:
            self.duplicate_chat(chat)
        elif chosen == move:
            name, ok = QInputDialog.getText(self, "폴더로 이동", "폴더 이름 (비우면 폴더에서 꺼내요)", text=chat["folder"])
            if ok:
                self.db.execute("UPDATE chats SET folder=? WHERE id=?", (name.strip()[:20], chat_id))
        elif chosen == export:
            self.export_chat(chat)
        self.db.commit()
        self.refresh_chats()

    def duplicate_chat(self, chat) -> None:
        now = time.time()
        new_id = self.db.execute(
            "INSERT INTO chats(title,model,created,updated,folder) VALUES(?,?,?,?,?)",
            (chat["title"] + " (복사본)", chat["model"], now, now, chat["folder"])).lastrowid
        messages = self.db.execute("SELECT * FROM messages WHERE chat_id=? ORDER BY id", (chat["id"],)).fetchall()
        for message in messages:
            message_id = self.db.execute(
                "INSERT INTO messages(chat_id,role,content,created,timeline) VALUES(?,?,?,?,?)",
                (new_id, message["role"], message["content"], message["created"], message["timeline"])).lastrowid
            for row in self.db.execute(
                    "SELECT file_path FROM message_attachments WHERE message_id=?", (message["id"],)).fetchall():
                # 원본 대화를 지워도 복사본의 첨부가 남도록 파일도 복사한다
                source = Path(row["file_path"])
                if source.is_file():
                    target = source.with_name(f"copy{new_id}-{source.name}")
                    shutil.copy2(source, target)
                    self.db.execute("INSERT INTO message_attachments(message_id,file_path) VALUES(?,?)",
                                    (message_id, str(target)))

    def export_chat(self, chat) -> None:
        name = re.sub(r"[^\w가-힣 .-]", "", chat["title"]).strip() or "chat"
        path, _ = QFileDialog.getSaveFileName(self, "마크다운으로 내보내기", name + ".md", "Markdown (*.md)")
        if not path:
            return
        rows = self.db.execute("SELECT role,content FROM messages WHERE chat_id=? ORDER BY id", (chat["id"],)).fetchall()
        parts = [("**나**" if row["role"] == "user" else "**AI**") + "\n\n" + row["content"] for row in rows]
        try:
            Path(path).write_text(f"# {chat['title']}\n\n" + "\n\n---\n\n".join(parts) + "\n", encoding="utf-8")
        except OSError as error:
            QMessageBox.warning(self, "내보내기", str(error))

    def delete_chat(self, chat_id: int | None = None) -> None:
        self.leave_secret()
        chat_id = chat_id or self.chat_id
        if not chat_id:
            return
        answer = QMessageBox.question(
            self, "대화 삭제", "이 대화와 메시지를 삭제할까요?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        current = chat_id == self.chat_id
        if current:
            self.detach_worker()
        attachment_rows = self.db.execute(
            "SELECT ma.file_path FROM message_attachments ma JOIN messages m ON m.id=ma.message_id WHERE m.chat_id=?",
            (chat_id,),
        ).fetchall()
        self.db.execute("DELETE FROM chats WHERE id=?", (chat_id,))
        self.db.commit()
        for row in attachment_rows:
            try:
                Path(row["file_path"]).unlink(missing_ok=True)
            except OSError:
                pass
        if current:
            self.chat_id = None
            self.chat_title.setText("새 채팅")
            self.show_welcome()
        self.refresh_chats()

    def send_message(self) -> None:
        text = self.input.toPlainText().strip()
        if not text and not self.pending_attachments:
            return
        if not text and self.pending_attachments:
            text = "첨부한 내용을 분석하고 설명해 줘."
        if self.worker and self.worker.isRunning():
            self.stop_chat()
            return
        if self.pending_attachments and len(self.pending_attachments) > 4:
            QMessageBox.warning(self, "이미지 첨부", "한 번에 최대 4장의 이미지만 첨부할 수 있습니다.")
            return
        if any(path.suffix.lower() in ATTACH_IMAGE_SUFFIXES for path in self.pending_attachments):
            selected_projector = self.projector_box.currentData() or ""
            active_projector = self.engine.projector_path.name if self.engine.projector_path else ""
            if not selected_projector:
                QMessageBox.warning(
                    self, "비전 모델이 필요합니다",
                    "'모델 관리'에서 비전 모델에 맞는 mmproj 인코더를 선택한 뒤 다시 보내 주세요.",
                )
                return
            if self.engine.is_running() and selected_projector != active_projector:
                self.engine.stop()  # 아래 자동 실행이 인코더를 포함해 다시 켠다
        if not self.engine.is_running():
            if self.model:
                # 모델이 골라져 있으면 알아서 켜고, 켜지면 입력한 내용을 그대로 보낸다
                if not (self.engine_worker and self.engine_worker.isRunning()):
                    self.connect_engine()
                self.send_after_start = True
                self.status.setText("○ 모델을 불러오는 중… 끝나면 바로 보냅니다")
            else:
                self.status.setText("○ 모델이 없습니다")
                self.navigate("models")
            return
        if not self.model:
            self.navigate("models")
            return
        if not self.chat_id:
            self.new_chat()
        now = time.time()
        self.db.execute(
            "INSERT INTO messages(chat_id,role,content,created) VALUES(?,?,?,?)",
            (self.chat_id, "user", text, now),
        )
        message_id = self.db.execute("SELECT last_insert_rowid()").fetchone()[0]
        for attachment_path in self.pending_attachments:
            self.db.execute(
                "INSERT INTO message_attachments(message_id,file_path) VALUES(?,?)",
                (message_id, str(attachment_path.resolve())),
            )
        attachment_names = [path.name for path in self.pending_attachments]
        self.pending_attachments.clear()
        self.update_attachment_info()
        self.db.execute("UPDATE chats SET updated=?,model=? WHERE id=?", (now, self.model, self.chat_id))
        self.db.commit()
        if self.chat_title.text() == "새 채팅":
            title = text[:36] + ("…" if len(text) > 36 else "")
            self.db.execute("UPDATE chats SET title=? WHERE id=?", (title, self.chat_id))
            self.db.commit()
            self.chat_title.setText(title)
        self.bubble("user", text, attachment_names)
        self.input.clear()
        self.answer = ""
        self.answer_label = self.bubble("assistant", "태스크를 준비하고 있어요…" if self.agent_mode.isChecked() else "생성 중…")
        self.answer_label.action_bar.hide()  # 답변이 다 오기 전에는 복사 등을 숨긴다
        messages = self.load_chat_messages(self.chat_id)
        if not self.engine.projector_path:
            # 비전 인코더 없이 실행 중이면 이전 이미지를 빼야 엔진이 거절하지 않는다
            messages = [{**message, "images": []} for message in messages]
        self.send.setText("■")
        if self.agent_mode.isChecked():
            self.task_images = []
            self.task_title = text[:34] + ("…" if len(text) > 34 else "")
            self.task_timeline = TaskTimeline()
            self.answer_label.parentWidget().layout().insertWidget(0, self.task_timeline)
            self.answer_label.hide()
            self.worker = AgentWorker(messages, self.connected_connectors())
            self.worker.activity.connect(self.agent_activity)
            self.worker.thought.connect(self.agent_thought)
            self.worker.tool_event.connect(self.agent_tool_event)
            self.worker.approval_requested.connect(self.agent_approval)
            self.worker.completed.connect(self.agent_done)
            self.worker.failed.connect(self.chat_error)
        else:
            self.worker = ChatWorker(messages)
            self.worker.token.connect(self.add_token)
            self.worker.completed.connect(self.chat_done)
            self.worker.failed.connect(self.chat_error)
        self.worker.start()

    def agent_activity(self, message: str) -> None:
        # 진행 상황은 타임라인이 보여 주므로 채팅창 위에는 따로 띄우지 않는다
        if message == "thinking":
            done = len(self.task_timeline.steps)
            self.task_timeline.add({"key": f"think{done}",
                                    "text": "작업 결과를 확인하는 중" if done else "요청을 살펴보는 중"})
            self.scroll_to_bottom()

    def agent_thought(self, note: str) -> None:
        self.task_timeline.add({"text": " ".join(note.split())})
        self.scroll_to_bottom()

    def agent_approval(self, request: ApprovalRequest) -> None:
        info = request.info or {"label": request.tool_name, "target": "", "detail": request.summary,
                                "impact": "내용을 확인한 뒤 허용하세요.", "risky": True}
        dialog = QDialog(self)
        dialog.setWindowTitle("태스크 작업 승인")
        dialog.setModal(True)
        dialog.setMinimumWidth(540)
        box = QVBoxLayout(dialog)
        box.setContentsMargins(24, 22, 24, 20)
        box.setSpacing(8)
        lead = QLabel("태스크 실행을 위해 허가가 필요해요")
        lead.setObjectName("Muted")
        box.addWidget(lead)
        title = QLabel(info["label"])
        title.setObjectName("PageTitle")
        box.addWidget(title)
        box.addSpacing(4)
        if info.get("target"):
            caption = QLabel("대상")
            caption.setObjectName("Muted")
            box.addWidget(caption)
            target = QPlainTextEdit(info["target"])
            target.setReadOnly(True)
            target.setStyleSheet("font-family:Consolas,'Cascadia Mono',monospace;")
            target.setFixedHeight(72 if "\n" in info["target"] or len(info["target"]) > 70 else 44)
            box.addWidget(target)
        if info.get("detail"):
            caption = QLabel("상세")
            caption.setObjectName("Muted")
            box.addWidget(caption)
            detail = QTextEdit()  # 픽셀 단위로 스크롤되어 끝에 빈 줄이 남지 않는다
            detail.setPlainText(info["detail"])
            detail.setObjectName("ApprovalDetail")
            detail.setReadOnly(True)
            detail.setStyleSheet("font-family:Consolas,'Cascadia Mono',monospace;")
            detail.setFixedHeight(170)
            detail.document().documentLayout().documentSizeChanged.connect(  # 내용 높이에 맞춘다
                lambda size, box=detail: box.setFixedHeight(
                    min(170, int(size.height()) + box.height() - box.viewport().height())))
            box.addWidget(detail)
        impact = QLabel(info.get("impact", ""))
        impact.setWordWrap(True)
        if info.get("risky"):
            impact.setStyleSheet("color:#ef6b5b;")
        else:
            impact.setObjectName("Muted")
        box.addWidget(impact)
        box.addSpacing(8)
        row = QHBoxLayout()
        row.addStretch(1)
        deny = QPushButton("거절")
        deny.setDefault(True)
        deny.clicked.connect(dialog.reject)
        row.addWidget(deny)
        allow = QPushButton("이번 한 번만 허용")
        allow.setObjectName("Primary")
        allow.setAutoDefault(False)
        allow.clicked.connect(dialog.accept)
        row.addWidget(allow)
        box.addLayout(row)
        deny.setFocus()
        QApplication.alert(self)  # 창이 뒤에 있으면 작업 표시줄이 깜빡인다
        request.decide(dialog.exec() == QDialog.DialogCode.Accepted)

    def agent_tool_event(self, event: dict) -> None:
        name = event.get("name", "")
        icon = name if name in TASK_ICONS else ("memory" if name.startswith("memory") else "file")
        state = {"waiting": " · 승인 대기", "error": " · 오류", "denied": " · 거절됨"}.get(event.get("state"), "")
        detail = " ".join((event.get("target") or "").split())[:140]
        if event.get("note"):
            detail = f"{detail}\n{event['note']}".strip()
        self.task_timeline.add({"key": f"tool{event['id']}", "icon": icon,
                                "text": event.get("label", name) + state, "detail": detail,
                                "call": event.get("call"), "result": event.get("result")})  # 다음 턴의 기억용
        if event.get("image") and event["image"] not in self.task_images:
            self.task_images.append(event["image"])
        self.scroll_to_bottom()

    def show_task_answer(self, label, answer: str, images: list[str]) -> None:
        """설명 → 만든 이미지 → 이어지는 글 순서로 보여 준다."""
        paths = [OUTPUT_DIR / Path(name).name for name in images]
        paths = [path for path in paths if path.is_file()]
        head, _, rest = answer.partition("\n\n") if paths else (answer, "", "")
        label.setText(head)
        label.show()
        layout = label.parentWidget().layout()
        index = layout.indexOf(label) + 1
        for path in paths:
            picture = QLabel()
            source = QPixmap(str(path)).scaled(
                460, 460, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            rounded = QPixmap(source.size())
            rounded.fill(Qt.GlobalColor.transparent)
            painter = QPainter(rounded)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(source))
            painter.drawRoundedRect(rounded.rect(), 14, 14)
            painter.end()
            picture.setPixmap(rounded)
            layout.insertWidget(index, picture)
            index += 1
        if rest:
            layout.insertWidget(index, RichMessageLabel(rest))
            label.raw_text = answer  # 복사 버튼은 답변 전체를 복사한다

    def agent_done(self, answer: str) -> None:
        self.answer_label.action_bar.show()
        self.answer = answer
        timeline = self.task_timeline
        timeline.finish(self.task_title)
        self.show_task_answer(self.answer_label, answer, self.task_images)
        if answer:
            saved = json.dumps({"title": timeline.title, "steps": timeline.steps, "images": self.task_images},
                               ensure_ascii=False)
            self.db.execute(
                "INSERT INTO messages(chat_id,role,content,created,timeline) VALUES(?,?,?,?,?)",
                (self.chat_id, "assistant", answer, time.time(), saved),
            )
            self.db.commit()
        self.send.setText("↑")
        self.worker = None
        self.status.setText(f"● {self.engine.backend.upper()} 엔진")
        self.refresh_chats()

    def add_token(self, token: str) -> None:
        self.answer += token
        self.answer_label.setText(self.answer)
        bar = self.scroll.verticalScrollBar()
        if bar.maximum() - bar.value() < 120:
            bar.setValue(bar.maximum())

    def chat_done(self, stats: dict) -> None:
        self.answer_label.action_bar.show()
        if self.answer:
            self.db.execute(
                "INSERT INTO messages(chat_id,role,content,created) VALUES(?,?,?,?)",
                (self.chat_id, "assistant", self.answer, time.time()),
            )
            self.db.commit()
        if not self.answer:
            self.answer_label.setText("응답이 취소되었거나 비어 있습니다.")
        self.send.setText("↑")
        self.worker = None
        self.refresh_chats()
        parts = []
        if stats.get("ttft_s") is not None:
            parts.append(f"첫 토큰 {stats['ttft_s']}초")
        if stats.get("tokens_per_second") is not None:
            parts.append(f"{stats['tokens_per_second']} token/s")
        self.status.setText(" · ".join(parts) if parts else f"● {self.engine.backend.upper()} 엔진")

    def chat_error(self, message: str) -> None:
        self.answer_label.action_bar.show()
        self.answer_label.setText(self.answer + "\n\n오류: " + message)
        if isinstance(self.worker, AgentWorker):
            self.task_timeline.finish("작업을 끝내지 못했어요", "작업 중단")
            self.answer_label.show()
        self.send.setText("↑")
        self.worker = None

    def detach_worker(self) -> None:
        """채팅을 바꾸거나 지울 때: 생성 중인 작업을 화면에서 떼고, 받은 부분은 원래 채팅에 저장한다."""
        worker = self.worker
        if worker is None:
            return
        self.worker = None
        signals = ["completed", "failed"]
        signals += ["activity", "thought", "tool_event", "approval_requested"] if isinstance(worker, AgentWorker) else ["token"]
        for name in signals:
            getattr(worker, name).disconnect()
        worker.stop()
        if self.answer and self.chat_id and isinstance(worker, ChatWorker):
            self.db.execute(
                "INSERT INTO messages(chat_id,role,content,created) VALUES(?,?,?,?)",
                (self.chat_id, "assistant", self.answer, time.time()),
            )
            self.db.commit()
        self.answer = ""
        self.send.setText("↑")
        # 스레드가 끝나기 전에 객체가 사라지면 앱이 죽으므로 참조를 잡아 둔다
        self.retired_workers = [w for w in self.retired_workers if w.isRunning()] + [worker]

    def stop_chat(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.send.setText("중지 중…")

    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        if (
            obj is self.input
            and event.type() == QEvent.Type.KeyPress
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        ):
            self.send_message()
            return True
        return super().eventFilter(obj, event)

    def backup_chats(self) -> None:
        self.leave_secret()
        name = f"local-ai-studio-chats-{time.strftime('%Y%m%d')}.db"
        path, _ = QFileDialog.getSaveFileName(self, "대화 백업", name, "대화 백업 (*.db)")
        if not path:
            return
        try:
            if Path(path).resolve() == (DATA / "studio.sqlite3").resolve():
                raise OSError("앱이 사용 중인 파일에는 저장할 수 없습니다.")
            temporary = Path(path + ".tmp")
            temporary.unlink(missing_ok=True)
            with contextlib.closing(sqlite3.connect(temporary)) as target:
                self.db.backup(target)
            temporary.replace(path)
        except (OSError, sqlite3.Error) as error:
            QMessageBox.warning(self, "대화 백업", str(error))

    def restore_chats(self) -> None:
        self.leave_secret()
        path, _ = QFileDialog.getOpenFileName(self, "대화 복원", "", "대화 백업 (*.db)")
        if not path:
            return
        try:
            added = import_chats(self.db, Path(path))
        except (OSError, sqlite3.Error) as error:
            QMessageBox.warning(self, "대화 복원", f"백업 파일을 읽지 못했습니다: {error}")
            return
        self.refresh_chats()
        QMessageBox.information(self, "대화 복원", f"대화 {added}개를 추가했습니다.")

    def reset_data(self) -> None:
        self.leave_secret()
        answer = QMessageBox.question(
            self, "앱 데이터 초기화",
            "대화, 설정, 다운로드 모델, 첨부파일, 캐시와 로그를 모두 삭제합니다. 계속할까요?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        phrase, ok = QInputDialog.getText(self, "최종 확인", "계속하려면 DELETE 입력:")
        if not ok or phrase != "DELETE":
            return
        self.stop_chat()
        if self.download_worker and self.download_worker.isRunning():
            self.download_worker.cancel()
        background = (
            self.worker, self.download_worker, self.catalog_worker,
            self.search_worker, self.engine_worker, self.bench_worker,
            self.hardware_worker, getattr(self, "img_worker", None),
            getattr(self, "img_dl", None), getattr(self, "img_catalog_worker", None), *self.retired_workers,
            getattr(self, "update_check", None), getattr(self, "update_download", None),
        )
        still_running = [worker for worker in background if worker is not None and worker.isRunning()]
        if still_running:
            QMessageBox.information(
                self, "앱 데이터 초기화",
                "백그라운드 작업이 아직 실행 중입니다. 작업이 끝난 뒤 다시 초기화해 주세요.\n"
                "실행 중인 작업이 있는 상태에서는 앱 데이터를 삭제하지 않습니다.",
            )
            return
        if self.capture_overlay is not None:
            self.capture_overlay.close()
        self.engine.stop()
        self.db.close()
        try:
            shutil.rmtree(DATA)
            prepare_storage()
            self.db = connect_db()
            self.real_db = self.db
            self.chat_id = None
            self.model = ""
            self.pending_attachments.clear()
            self.update_attachment_info()
            self.apply_theme()
            self.refresh_chats()
            self.refresh_models()
            self.show_welcome()
            self.engine_text.setText("앱 데이터가 초기화됐습니다.")
        except Exception as exc:
            prepare_storage()
            self.db = connect_db()  # 삭제에 실패해도 앱은 계속 쓸 수 있게
            self.real_db = self.db
            self.refresh_chats()
            QMessageBox.critical(self, "앱 데이터 초기화", str(exc))

    def closeEvent(self, event) -> None:
        self.leave_secret()
        self.stop_chat()
        for cancellable in (
            self.download_worker, getattr(self, "img_worker", None),
            getattr(self, "img_dl", None), getattr(self, "update_download", None),
        ):
            if cancellable is not None and cancellable.isRunning():
                cancel = getattr(cancellable, "cancel", None)
                if callable(cancel):
                    cancel()
        workers = (
            self.worker, self.download_worker, self.catalog_worker,
            self.search_worker, self.engine_worker, self.bench_worker,
            self.hardware_worker, getattr(self, "img_worker", None),
            getattr(self, "img_dl", None), getattr(self, "agent_worker", None),
        )
        active = []
        for worker in (*workers, *self.retired_workers, getattr(self, "img_catalog_worker", None),
                       getattr(self, "update_check", None), getattr(self, "update_download", None)):
            if worker is not None and worker.isRunning():
                worker.wait(1200)
                if worker.isRunning():
                    active.append(worker)
        if active:
            event.ignore()
            self.status.setText("○ 백그라운드 작업 종료 대기 중 · 작업이 끝나면 앱을 닫아 주세요")
            QTimer.singleShot(800, self.close)
            return
        if self.capture_overlay is not None:
            self.capture_overlay.close()
        self.engine.stop()
        self.db.close()
        super().closeEvent(event)


def load_fonts() -> None:
    """웹과 같은 글꼴(Pretendard)을 앱에 담아 쓴다."""
    for path in (Path(__file__).resolve().parent / "assets" / "fonts").glob("*.otf"):
        QFontDatabase.addApplicationFont(str(path))


def smoke_test() -> int:
    """빌드 검사: 창을 만들어 모든 화면을 한 번씩 열고 끝낸다. 실패하면 0 이 아닌 값."""
    app = QApplication(sys.argv)
    try:
        prepare_storage()
        load_fonts()
        window = MainWindow(connect_db(), LocalEngine())
        window.show()
        for page in ("chat", "library", "image", "models", "connector", "settings"):
            window.navigate(page)
            app.processEvents()
    except Exception:
        traceback.print_exc()
        return 1
    return 0


def main() -> int:
    if "--smoke-test" in sys.argv:
        sys.excepthook = lambda *details: os._exit(1)  # 창 안에서 난 오류도 실패로 본다
        os._exit(smoke_test())
    try:
        prepare_storage()
    except Exception as exc:
        app = QApplication(sys.argv)
        QMessageBox.critical(None, "Local AI Studio", str(exc))
        return 2
    app = QApplication(sys.argv)
    ensure_desktop_shortcut()
    load_fonts()
    database = connect_db()
    engine = LocalEngine()
    window = MainWindow(database, engine)
    window.show()
    if can_update():
        QTimer.singleShot(2000, window.check_update_on_start)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
