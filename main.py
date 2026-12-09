import os
import re
import sys
import copy
import json
import math
import time
import uuid
import html
import base64
import random
import shutil
import socket
import hashlib
import zipfile
import tempfile
import traceback
import subprocess
from datetime import datetime

import requests
import minecraft_launcher_lib
from PySide6.QtCore import (
    QThread, Signal, Qt, QTimer, QPropertyAnimation, QEasingCurve, Property,
    QPointF, QPoint, QRectF, QSize, QUrl
)
from PySide6.QtGui import (
    QColor, QImage, QPixmap, QPainter, QIcon, QPen, QPainterPath, QPolygonF,
    QLinearGradient, QBrush, QFont, QFontMetrics, QDesktopServices
)
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QFrame, QStackedWidget,
    QLineEdit, QPushButton, QLabel, QProgressBar, QComboBox, QListWidget,
    QListWidgetItem, QSpinBox, QColorDialog, QFileDialog, QMessageBox,
    QPlainTextEdit, QCheckBox, QScrollArea, QMenu, QSizeGrip, QSizePolicy,
    QGraphicsOpacityEffect
)

APP_VERSION = "0.5"
TELEGRAM_URL = "https://t.me/NexusVibecode"
GITHUB_URL = "https://github.com/NexusVibecode/NexusLauncher"

BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))  # _MEIPASS нужен для .exe
LOGO_PATH = os.path.join(BASE_DIR, "logo.svg")

MINECRAFT_DIR = os.path.join(os.path.expanduser("~"), ".nexuslauncher")
INSTANCES_DIR = os.path.join(MINECRAFT_DIR, "instances")
BACKUPS_DIR = os.path.join(MINECRAFT_DIR, "backups")
CACHE_DIR = os.path.join(MINECRAFT_DIR, "cache")
ICON_DIR = os.path.join(CACHE_DIR, "icons")
CONFIG_PATH = os.path.join(MINECRAFT_DIR, "launcher_config.json")
AUTHLIB_PATH = os.path.join(MINECRAFT_DIR, "authlib-injector.jar")
META_NAME = ".nexus_meta.json"
HEADERS = {"User-Agent": f"NexusLauncher/{APP_VERSION} (personal project)"}

ELY_AUTH = "https://authserver.ely.by/auth"
ELY_AUTHLIB_URL = "https://authserver.ely.by/api/authlib-injector"
AUTHLIB_LATEST = "https://authlib-injector.yushi.moe/artifact/latest.json"
MOJANG_MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
MODRINTH = "https://api.modrinth.com/v2"

LOADERS = ["Vanilla", "Fabric", "Forge", "OptiFine"]

KINDS = {
    "Моды": ("mod", "mods"),
    "Ресурспаки": ("resourcepack", "resourcepacks"),
    "Шейдеры": ("shader", "shaderpacks"),
}

COLOR_PRESETS = ["#6750A4", "#1E88E5", "#00897B", "#43A047", "#F9A825", "#E53935", "#D81B60"]

NAV_ITEMS = ["Главная", "Аккаунты", "Сборки", "Каталог", "Моды", "Ресурспаки",
             "Мультиплеер", "Консоль", "Достижения", "Настройки"]
(ROW_HOME, ROW_ACCOUNTS, ROW_INSTANCES, ROW_CATALOG, ROW_MODS, ROW_PACKS,
 ROW_MULTI, ROW_CONSOLE, ROW_ACH, ROW_SETTINGS) = range(10)
ROW_TO_PAGE = [0, 1, 2, 3, 4, 4, 5, 6, 7, 8]

LAN_RE = re.compile(r"Started (?:serving )?on (\d{2,5})")
LIB_ERROR_RE = re.compile(
    r"(NoClassDefFoundError|ClassNotFoundException|Could not find or load main class|"
    r"Unable to access jarfile|ZipException|invalid LOC header|Invalid or corrupt jarfile)")

DEFAULT_CONFIG = {
    "accounts": [],
    "active_account": "",
    "seed_color": "#6750A4",
    "theme": "dark",
    "show_landscape": True,
    "ram_gb": 2,
    "jvm_args": "",
    "java_path": "",
    "res_w": 0,
    "res_h": 0,
    "hide_launcher": True,
    "instances": [],
    "selected": "",
    "unlocked": [],
    "stats": {"launches": 0, "mods_installed": 0},
}

PALETTE = {}


# ---------- Конфиг, аккаунты, сборки ----------

def load_config():
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    raw = {}
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        pass
    cfg.update(raw)
    cfg["stats"] = {**DEFAULT_CONFIG["stats"], **(cfg.get("stats") or {})}

    if not cfg["accounts"]:  # миграция со старого формата (один аккаунт)
        accs = [{"id": uuid.uuid4().hex, "type": "offline", "name": raw.get("nickname", "Player")}]
        ely = raw.get("ely") or {}
        if ely.get("name"):
            accs.append({"id": uuid.uuid4().hex, "type": "ely", **ely})
        cfg["accounts"] = accs
        use_ely = raw.get("account_type") == "ely" and len(accs) > 1
        cfg["active_account"] = accs[1]["id"] if use_ely else accs[0]["id"]
    for old in ("account_type", "nickname", "ely"):
        cfg.pop(old, None)
    if not any(a["id"] == cfg["active_account"] for a in cfg["accounts"]):
        cfg["active_account"] = cfg["accounts"][0]["id"]

    if not cfg["instances"]:
        cfg["instances"] = [{"name": "Основной", "version": "1.21.1", "loader": "Vanilla"}]
        cfg["selected"] = "Основной"
    return cfg


def save_config(cfg):
    os.makedirs(MINECRAFT_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def safe_name(name):
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip() or "instance"


def instance_dir(inst):
    return os.path.join(INSTANCES_DIR, safe_name(inst["name"]))


def mod_loader_of(inst):
    """Какой загрузчик указывать при поиске модов на Modrinth."""
    loader = inst["loader"]
    if loader == "Fabric":
        return "fabric"
    if loader == "Forge":
        return "forge"
    if loader == "Сборка":
        lid = inst.get("launch_id", "").lower()
        for key in ("neoforge", "fabric", "quilt", "forge"):
            if key in lid:
                return key
    return None


def invite_loader(inst):
    ml = mod_loader_of(inst)
    if ml == "fabric":
        return "Fabric"
    if ml == "forge":
        return "Forge"
    return "Vanilla"


def offline_uuid(name):
    digest = hashlib.md5(("OfflinePlayer:" + name).encode("utf-8")).digest()
    return str(uuid.UUID(bytes=digest, version=3))


def fmt_time(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return "меньше минуты"
    h, m = seconds // 3600, (seconds % 3600) // 60
    return f"{h} ч {m} мин" if h else f"{m} мин"


def sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def download_file(url, path):
    r = requests.get(url, headers=HEADERS, timeout=120)
    r.raise_for_status()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as out:
        out.write(r.content)


def cached_download(url):
    os.makedirs(ICON_DIR, exist_ok=True)
    path = os.path.join(ICON_DIR, hashlib.sha1(url.encode("utf-8")).hexdigest())
    if os.path.exists(path):
        with open(path, "rb") as f:
            return f.read()
    r = requests.get(url, headers=HEADERS, timeout=10)
    r.raise_for_status()
    with open(path, "wb") as f:
        f.write(r.content)
    return r.content


def open_folder(path):
    os.makedirs(path, exist_ok=True)
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        pass


def open_url(url):
    QDesktopServices.openUrl(QUrl(url))


def lookup_ips():
    local, public = "", ""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local = s.getsockname()[0]
        s.close()
    except Exception:
        pass
    try:
        public = requests.get("https://api.ipify.org", timeout=6).text.strip()
    except Exception:
        pass
    return json.dumps({"local": local, "public": public})


# ---------- Метаданные скачанных файлов и проверка целостности ----------

def load_meta(folder):
    try:
        with open(os.path.join(folder, META_NAME), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_meta(folder, meta):
    try:
        with open(os.path.join(folder, META_NAME), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
    except OSError:
        pass


def record_meta(folder, filename, url, sha1):
    meta = load_meta(folder)
    meta[filename] = {"url": url, "sha1": sha1}
    save_meta(folder, meta)


def download_verified(url, path, expected_sha1=None):
    """Скачивает файл и проверяет хеш. Возвращает фактический sha1."""
    download_file(url, path)
    actual = sha1_of(path)
    if expected_sha1 and actual.lower() != expected_sha1.lower():
        os.remove(path)
        raise Exception("файл скачался повреждённым (не совпал хеш), попробуй ещё раз")
    return actual


def check_content_integrity(root, log):
    """Проверяет .jar/.zip в папках сборки. Возвращает текстовый отчёт."""
    checked = bad = fixed = unfixable = 0
    for sub in ("mods", "resourcepacks", "shaderpacks"):
        folder = os.path.join(root, sub)
        if not os.path.isdir(folder):
            continue
        meta = load_meta(folder)
        for name in sorted(os.listdir(folder)):
            low = name.lower()
            if not low.endswith((".jar", ".zip", ".jar.disabled")):
                continue
            path = os.path.join(folder, name)
            checked += 1
            key = name[:-len(".disabled")] if low.endswith(".disabled") else name
            entry = meta.get(key) or meta.get(name)
            ok = True
            try:
                with zipfile.ZipFile(path) as z:
                    ok = z.testzip() is None
            except Exception:
                ok = False
            if ok and entry and entry.get("sha1"):
                try:
                    ok = sha1_of(path).lower() == entry["sha1"].lower()
                except OSError:
                    ok = False
            if ok:
                continue
            bad += 1
            log(f"Повреждён файл: {sub}/{name}")
            if entry and entry.get("url"):
                try:
                    tmp = path + ".tmp"
                    download_verified(entry["url"], tmp, entry.get("sha1"))
                    os.replace(tmp, path)
                    fixed += 1
                    log(f"  исправлено: {name} скачан заново")
                    continue
                except Exception as e:
                    log(f"  не удалось исправить: {e}")
            unfixable += 1
    text = f"Проверено файлов: {checked}. Повреждено: {bad}, исправлено: {fixed}"
    if unfixable:
        text += f", не удалось исправить: {unfixable} (удали и поставь их заново)"
    return text


# ---------- Установка старых версий Forge (1.7.10 и подобных) ----------

def maven_path(coord):
    ext = "jar"
    if "@" in coord:
        coord, ext = coord.split("@", 1)
    parts = coord.split(":")
    group, name, version = parts[0], parts[1], parts[2]
    classifier = parts[3] if len(parts) > 3 else None
    fname = f"{name}-{version}" + (f"-{classifier}" if classifier else "") + f".{ext}"
    return f"{group.replace('.', '/')}/{name}/{version}/{fname}"


def install_legacy_forge(forge_version, say, log):
    """Ставит Forge, у которого нет автоустановки в библиотеке. Возвращает id версии."""
    url = (f"https://maven.minecraftforge.net/net/minecraftforge/forge/"
           f"{forge_version}/forge-{forge_version}-installer.jar")
    jar_path = os.path.join(CACHE_DIR, f"forge-{forge_version}-installer.jar")
    if not os.path.exists(jar_path):
        say(f"Скачиваю установщик Forge {forge_version}...")
        download_file(url, jar_path)

    with zipfile.ZipFile(jar_path) as z:
        names = set(z.namelist())
        profile = json.loads(z.read("install_profile.json").decode("utf-8"))
        info = profile.get("versionInfo")
        if not info:
            raise Exception("у этой версии Forge неподдерживаемый формат установщика")
        vid = info["id"]
        vdir = os.path.join(MINECRAFT_DIR, "versions", vid)
        os.makedirs(vdir, exist_ok=True)
        with open(os.path.join(vdir, vid + ".json"), "w", encoding="utf-8") as f:
            json.dump(info, f, indent=2)

        meta = profile.get("install", {})
        say("Устанавливаю Forge...")
        if meta.get("path"):
            dest = os.path.join(MINECRAFT_DIR, "libraries", *maven_path(meta["path"]).split("/"))
            if not os.path.exists(dest):
                member = meta.get("filePath")
                if member not in names:
                    member = next((n for n in names if n.endswith("universal.jar")), None)
                if member:
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    with open(dest, "wb") as out:
                        out.write(z.read(member))

        for entry in info.get("libraries", []):
            name = entry.get("name")
            if not name or entry.get("clientreq") is False:
                continue
            rel = maven_path(name)
            dest = os.path.join(MINECRAFT_DIR, "libraries", *rel.split("/"))
            if os.path.exists(dest):
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if "maven/" + rel in names:
                with open(dest, "wb") as out:
                    out.write(z.read("maven/" + rel))
                continue
            bases = []
            if entry.get("url"):
                base = entry["url"].replace("http://files.minecraftforge.net/maven/",
                                            "https://maven.minecraftforge.net/")
                bases.append(base.replace("http://", "https://"))
            bases += ["https://maven.minecraftforge.net/", "https://libraries.minecraft.net/",
                      "https://repo1.maven.org/maven2/"]
            done = False
            for base in bases:
                if not base.endswith("/"):
                    base += "/"
                try:
                    download_file(base + rel, dest)
                    done = True
                    break
                except Exception:
                    continue
            if not done:
                log(f"Не удалось скачать библиотеку {name}")
    return vid


def ensure_java(mc_version, callback, say):
    """Находит или скачивает Java нужной версии (для старых версий игры это Java 8)."""
    lib = minecraft_launcher_lib
    comp = None
    try:
        vjson = os.path.join(MINECRAFT_DIR, "versions", mc_version, mc_version + ".json")
        with open(vjson, "r", encoding="utf-8") as f:
            comp = (json.load(f).get("javaVersion") or {}).get("component")
    except Exception:
        pass
    comp = comp or "jre-legacy"
    try:
        path = lib.runtime.get_executable_path(comp, MINECRAFT_DIR)
        if not path:
            say(f"Скачиваю Java ({comp})...")
            lib.runtime.install_jvm_runtime(comp, MINECRAFT_DIR, callback=callback)
            path = lib.runtime.get_executable_path(comp, MINECRAFT_DIR)
        return path
    except Exception:
        return None


# ---------- Цвета и палитра Material You ----------

def rgba(hexcol, a):
    c = QColor(hexcol)
    return f"rgba({c.red()},{c.green()},{c.blue()},{a})"


def mix(c1, c2, t):
    a, b = QColor(c1), QColor(c2)
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
        round(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


def make_palette(seed_hex, dark=True):
    seed = QColor(seed_hex)
    h = seed.hslHueF()
    if h < 0:
        h = 0.0

    def tone(t, s):
        return QColor.fromHslF(h, min(s, 1.0), t / 100).name()

    if dark:
        d = {
            "primary": tone(80, 0.70),
            "on_primary": tone(20, 0.60),
            "primary_container": tone(30, 0.45),
            "on_primary_container": tone(90, 0.80),
            "secondary_container": tone(30, 0.15),
            "on_secondary_container": tone(90, 0.30),
            "surface": tone(8, 0.12),
            "surface_container": tone(13, 0.12),
            "surface_container_high": tone(18, 0.12),
            "on_surface": tone(90, 0.10),
            "on_surface_variant": tone(78, 0.10),
            "outline": tone(55, 0.08),
        }
    else:
        d = {
            "primary": tone(40, 0.60),
            "on_primary": tone(100, 0.0),
            "primary_container": tone(90, 0.80),
            "on_primary_container": tone(15, 0.80),
            "secondary_container": tone(90, 0.30),
            "on_secondary_container": tone(15, 0.30),
            "surface": tone(98, 0.40),
            "surface_container": tone(94, 0.30),
            "surface_container_high": tone(90, 0.25),
            "on_surface": tone(10, 0.10),
            "on_surface_variant": tone(32, 0.10),
            "outline": tone(50, 0.08),
        }
    d["surface_a"] = rgba(d["surface"], 215)
    d["surface_container_a"] = rgba(d["surface_container"], 205)
    d["surface_container_high_a"] = rgba(d["surface_container_high"], 225)
    return d


STYLE_TEMPLATE = """
* { font-family: 'Segoe UI', 'Roboto', sans-serif; font-size: 15px; }
QWidget#root { background: @surface; }
QWidget { color: @on_surface; }
QLabel { background: transparent; }
QLabel#title { font-size: 28px; font-weight: 600; }
QLabel#hero { font-size: 36px; font-weight: 700; }
QLabel#bignum { font-size: 24px; font-weight: 700; }
QLabel#subtitle { color: @on_surface_variant; }
QLabel#section { font-size: 18px; font-weight: 600; }
QLabel#chip { background: @secondary_container; color: @on_secondary_container;
              padding: 6px 14px; border-radius: 14px; }
QLabel#toast { background: @primary_container; color: @on_primary_container;
               padding: 14px 22px; border-radius: 18px; font-weight: 600; }

QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }

QFrame#sidebar { background: @surface_a; border: none; }
QFrame#card { background: @surface_container_a; border-radius: 24px; }
QFrame#icard { background: @surface_container_a; border-radius: 22px; border: 2px solid transparent; }
QFrame#icard[selected="true"] { border: 2px solid @primary; }

QListWidget#nav { background: transparent; border: none; outline: none; }
QListWidget#nav::item { padding: 11px 18px; border-radius: 22px; margin: 2px 0; color: @on_surface_variant; }
QListWidget#nav::item:selected { background: @secondary_container; color: @on_secondary_container; font-weight: 600; }
QListWidget#nav::item:hover:!selected { background: @surface_container_high_a; }

QLineEdit, QComboBox, QSpinBox {
    background: @surface_container_high_a; border: none; border-bottom: 2px solid @outline;
    border-top-left-radius: 14px; border-top-right-radius: 14px;
    border-bottom-left-radius: 4px; border-bottom-right-radius: 4px;
    padding: 11px 14px; selection-background-color: @primary_container;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border-bottom: 2px solid @primary; }
QComboBox::drop-down { border: none; width: 28px; }
QComboBox QAbstractItemView { background: @surface_container_high; border-radius: 12px;
    selection-background-color: @primary_container; outline: none; padding: 4px; }

QCheckBox { spacing: 10px; background: transparent; }
QCheckBox::indicator { width: 20px; height: 20px; border-radius: 6px;
                       border: 2px solid @outline; background: transparent; }
QCheckBox::indicator:checked { background: @primary; border: 2px solid @primary; }

QProgressBar { background: @surface_container_high_a; border: none; border-radius: 4px;
               height: 8px; text-align: center; color: transparent; }
QProgressBar::chunk { background: @primary; border-radius: 4px; }

QListWidget#modlist { background: @surface_container_a; border: none; border-radius: 18px; padding: 6px; outline: none; }
QListWidget#modlist::item { padding: 8px; border-radius: 12px; }
QListWidget#modlist::item:selected { background: @primary_container; color: @on_primary_container; }

QPlainTextEdit#console { background: @surface_container_a; border: none; border-radius: 18px; padding: 10px;
                         font-family: Consolas, 'Cascadia Mono', monospace; font-size: 12px; }

QMenu { background: @surface_container_high; border: 1px solid @outline; padding: 6px; }
QMenu::item { padding: 9px 22px; border-radius: 8px; }
QMenu::item:selected { background: @primary_container; color: @on_primary_container; }
QToolTip { background: @surface_container_high; color: @on_surface; border: 1px solid @outline; padding: 4px; }

QScrollBar:vertical { background: transparent; width: 10px; }
QScrollBar::handle:vertical { background: @outline; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 8px; }
QScrollBar::handle:horizontal { background: @outline; border-radius: 4px; min-width: 30px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
"""


def build_style(seed_hex, dark=True):
    qss = STYLE_TEMPLATE
    for key, value in sorted(make_palette(seed_hex, dark).items(), key=lambda kv: -len(kv[0])):
        qss = qss.replace("@" + key, value)
    return qss


# ---------- Скин: рисование и вращение ----------

def default_skin_image():
    """Рисует простой скин в стиле «Стива» (64x64), чтобы не использовать чужие текстуры."""
    img = QImage(64, 64, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)

    def faces(u, v, w, h, d):
        return {"top": (u + d, v, w, d), "bottom": (u + d + w, v, w, d),
                "right": (u, v + d, d, h), "front": (u + d, v + d, w, h),
                "left": (u + d + w, v + d, d, h), "back": (u + d + w + d, v + d, w, h)}

    def fill_box(u, v, w, h, d, color):
        for r in faces(u, v, w, h, d).values():
            p.fillRect(r[0], r[1], r[2], r[3], color)

    skin, hair = QColor("#c49a76"), QColor("#4b3621")
    shirt, pants, shoe = QColor("#00a9a9"), QColor("#3a3a9c"), QColor("#6b6b6b")

    fill_box(0, 0, 8, 8, 8, skin)
    f = faces(0, 0, 8, 8, 8)
    for name in ("top", "back"):
        r = f[name]
        p.fillRect(r[0], r[1], r[2], r[3], hair)
    for name in ("front", "left", "right"):
        r = f[name]
        p.fillRect(r[0], r[1], r[2], 2, hair)
    r = f["right"]
    p.fillRect(r[0], r[1], 3, r[3], hair)
    r = f["left"]
    p.fillRect(r[0] + 5, r[1], 3, r[3], hair)
    fx, fy = f["front"][0], f["front"][1]
    p.fillRect(fx, fy + 2, 1, 1, hair)
    p.fillRect(fx + 7, fy + 2, 1, 1, hair)
    p.fillRect(fx + 1, fy + 4, 2, 1, QColor("#ffffff"))
    p.fillRect(fx + 5, fy + 4, 2, 1, QColor("#ffffff"))
    p.fillRect(fx + 2, fy + 4, 1, 1, QColor("#3d3a8f"))
    p.fillRect(fx + 5, fy + 4, 1, 1, QColor("#3d3a8f"))
    p.fillRect(fx + 3, fy + 5, 2, 1, QColor("#8d6240"))
    p.fillRect(fx + 2, fy + 6, 4, 1, QColor("#7a4e32"))

    fill_box(16, 16, 8, 12, 4, shirt)
    t = faces(16, 16, 8, 12, 4)["top"]
    p.fillRect(t[0], t[1], t[2], t[3], skin)

    for (u, v) in ((40, 16), (32, 48)):
        fill_box(u, v, 4, 12, 4, skin)
        fs = faces(u, v, 4, 12, 4)
        for name in ("front", "back", "left", "right"):
            r = fs[name]
            p.fillRect(r[0], r[1], r[2], 4, shirt)
        r = fs["top"]
        p.fillRect(r[0], r[1], r[2], r[3], shirt)

    for (u, v) in ((0, 16), (16, 48)):
        fill_box(u, v, 4, 12, 4, pants)
        fs = faces(u, v, 4, 12, 4)
        for name in ("front", "back", "left", "right"):
            r = fs[name]
            p.fillRect(r[0], r[1] + r[3] - 2, r[2], 2, shoe)
        r = fs["bottom"]
        p.fillRect(r[0], r[1], r[2], r[3], shoe)
    p.end()
    return img


def normalize_skin(img):
    """Приводит любой скин к формату 64x64 (старые 64x32 тоже поддерживаются)."""
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    if img.width() != 64:
        img = img.scaledToWidth(64, Qt.TransformationMode.FastTransformation)
    if img.height() >= 64:
        return img.copy(0, 0, 64, 64)
    out = QImage(64, 64, QImage.Format.Format_ARGB32)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.drawImage(0, 0, img)

    def flip_box(su, sv, du, dv, w, h, d):
        def blit(sx, sy, fw, fh, dx, dy):
            part = img.copy(sx, sy, fw, fh).mirrored(True, False)
            p.drawImage(dx, dy, part)
        blit(su + d, sv, w, d, du + d, dv)
        blit(su + d + w, sv, w, d, du + d + w, dv)
        blit(su, sv + d, d, h, du + d + w, dv + d)
        blit(su + d, sv + d, w, h, du + d, dv + d)
        blit(su + d + w, sv + d, d, h, du, dv + d)
        blit(su + d + w + d, sv + d, w, h, du + d + w + d, dv + d)

    flip_box(40, 16, 32, 48, 4, 12, 4)   # левая рука из правой
    flip_box(0, 16, 16, 48, 4, 12, 4)    # левая нога из правой
    p.end()
    return out


# (текстура основы, размеры w/h/d, центр x/y/z, текстура второго слоя, раздувание слоя)
SKIN_PARTS = [
    ((0, 0), (8, 8, 8), (0, 4, 0), (32, 0), 0.5),
    ((16, 16), (8, 12, 4), (0, 14, 0), (16, 32), 0.25),
    ((40, 16), (4, 12, 4), (-6, 14, 0), (40, 32), 0.25),
    ((32, 48), (4, 12, 4), (6, 14, 0), (48, 48), 0.25),
    ((0, 16), (4, 12, 4), (-2, 26, 0), (0, 32), 0.25),
    ((16, 48), (4, 12, 4), (2, 26, 0), (0, 48), 0.25),
]


class SkinViewer(QWidget):
    """Объёмный скин игрока, который можно крутить мышкой."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(200, 220)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.skin = default_skin_image()
        self._cache = {}
        self.angle = 28.0
        self.velocity = 0.0
        self.dragging = False
        self._last_x = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(25)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_skin(self, img):
        self.skin = normalize_skin(img) if img is not None else default_skin_image()
        self._cache.clear()
        self.update()

    def _tick(self):
        if self.dragging or not self.isVisible():
            return
        if abs(self.velocity) > 0.15:
            self.angle += self.velocity
            self.velocity *= 0.94
        else:
            self.velocity = 0.0
            self.angle += 0.35
        self.angle %= 360.0
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.dragging = True
            self.velocity = 0.0
            self._last_x = e.position().x()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self.dragging:
            dx = e.position().x() - self._last_x
            self._last_x = e.position().x()
            self.angle = (self.angle + dx * 0.9) % 360.0
            self.velocity = dx * 0.9
            self.update()

    def mouseReleaseEvent(self, e):
        self.dragging = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseDoubleClickEvent(self, e):
        self.angle = 28.0
        self.velocity = 0.0
        self.update()

    def _face(self, tex, shade):
        key = (tex, shade)
        if key not in self._cache:
            img = self.skin.copy(*tex)
            if shade:
                p = QPainter(img)
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
                p.fillRect(img.rect(), QColor(0, 0, 0, shade * 16))
                p.end()
            self._cache[key] = img
        return self._cache[key]

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        W, H = self.width(), self.height()
        S = min((H - 24) / 32.0, (W - 20) / 20.0)
        cx = W / 2.0
        top = (H - 32 * S) / 2.0 - 4
        th = math.radians(self.angle)
        cs, sn = math.cos(th), math.sin(th)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 70))
        p.drawEllipse(QPointF(cx, top + 32 * S + 6), 7 * S, 1.2 * S)

        faces = []
        for (u, v), (w, h, d), (mx, my, mz), (ou, ov), grow in SKIN_PARTS:
            for (tu, tv), ex in (((u, v), 0.0), ((ou, ov), grow)):
                hw, hh, hd = w / 2 + ex, h / 2 + ex, d / 2 + ex
                y0 = my - hh
                defs = (
                    ((mx - hw, mz + hd), (mx + hw, mz + hd), cs, (tu + d, tv + d, w, h)),
                    ((mx + hw, mz - hd), (mx - hw, mz - hd), -cs, (tu + d + w + d, tv + d, w, h)),
                    ((mx - hw, mz - hd), (mx - hw, mz + hd), sn, (tu, tv + d, d, h)),
                    ((mx + hw, mz + hd), (mx + hw, mz - hd), -sn, (tu + d + w, tv + d, d, h)),
                )
                for a, b, nz, tex in defs:
                    if nz <= 0.01:
                        continue
                    xa = a[0] * cs + a[1] * sn
                    xb = b[0] * cs + b[1] * sn
                    za = -a[0] * sn + a[1] * cs
                    zb = -b[0] * sn + b[1] * cs
                    faces.append(((za + zb) / 2.0, xa, xb, y0, hh * 2, tex, nz))
        faces.sort(key=lambda f: f[0])
        for _, xa, xb, y0, fh, tex, nz in faces:
            width = abs(xb - xa) * S
            if width < 0.5:
                continue
            img = self._face(tex, min(6, int((1.0 - nz) * 7)))
            target = QRectF(cx + min(xa, xb) * S, top + y0 * S, width, fh * S)
            p.drawImage(target, img, QRectF(0, 0, img.width(), img.height()))
        p.end()


# ---------- Иконки сборок ----------

LOADER_COLORS = {
    "Vanilla": ("#5da13a", "#8b5a2b", "#6e4620"),
    "Fabric": ("#efe6c8", "#d4c79a", "#b5a878"),
    "Forge": ("#f08a3c", "#c96a22", "#9a4f17"),
    "OptiFine": ("#6cc2ff", "#3f98d6", "#2b72a8"),
    "Сборка": ("#b18cff", "#8a63d2", "#6a46ac"),
}


def cube_pixmap(top, left, right, size=64):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    s = float(size)

    def poly(points, color):
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(x * s, y * s) for x, y in points]))

    poly([(.5, .06), (.92, .27), (.5, .48), (.08, .27)], top)
    poly([(.08, .27), (.5, .48), (.5, .94), (.08, .72)], left)
    poly([(.5, .48), (.92, .27), (.92, .72), (.5, .94)], right)
    p.end()
    return pm


def instance_pixmap(inst, size=56):
    path = os.path.join(instance_dir(inst), "nexus_icon.img")
    if os.path.exists(path):
        pm = QPixmap()
        if pm.load(path) and not pm.isNull():
            return pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    colors = LOADER_COLORS.get(inst["loader"], LOADER_COLORS["Vanilla"])
    return cube_pixmap(*colors, size=size)


# ---------- Пейзаж на заднем фоне ----------

def paint_landscape(width, height, seed_hex, dark):
    """Пиксельный пейзаж в оттенках темы. Рисуется мелко и растягивается без сглаживания."""
    scale = 6
    w, h = max(width // scale, 40), max(height // scale, 30)
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    p = QPainter(img)
    hue = QColor(seed_hex).hslHueF()
    if hue < 0:
        hue = 0.72

    def col(dh, s, l):
        return QColor.fromHslF((hue + dh) % 1.0, min(max(s, 0.0), 1.0), min(max(l, 0.0), 1.0))

    grad = QLinearGradient(0, 0, 0, h * 0.64)
    grad.setColorAt(0.0, col(0.0, .55, .10))
    grad.setColorAt(0.55, col(0.02, .60, .30))
    grad.setColorAt(1.0, col(-0.07, .80, .55))
    p.fillRect(0, 0, w, h, QBrush(grad))

    rng = random.Random(7)
    sx, sy = int(w * 0.60), int(h * 0.40)
    p.setOpacity(0.2)
    p.fillRect(sx - 4, sy - 4, 15, 15, col(-0.09, .95, .80))
    p.setOpacity(1.0)
    p.fillRect(sx, sy, 7, 7, col(-0.10, .95, .84))
    p.setOpacity(0.25)
    for _ in range(6):
        cx, cy, cw = rng.randint(0, w), rng.randint(int(h * .07), int(h * .30)), rng.randint(10, 26)
        p.fillRect(cx, cy, cw, 2, col(0.0, .5, .60))
        p.fillRect(cx + 3, cy - 1, max(cw - 8, 2), 1, col(0.0, .5, .60))
    p.setOpacity(1.0)

    def terrain(base, amps, freqs, color, trees, tree_col, off):
        r = random.Random(1000 + off)
        phases = [r.uniform(0, 6.28) for _ in amps]
        ys = []
        for x in range(w):
            y = base
            for a, f, ph in zip(amps, freqs, phases):
                y -= a * (math.sin(x * f + ph) + 1) / 2
            ys.append(int(y))
        for x, y in enumerate(ys):
            p.fillRect(x, y, 1, h - y, color)
        for _ in range(trees):
            x = r.randint(2, w - 3)
            y, th = ys[x], r.randint(3, 5)
            p.fillRect(x, y - th, 1, th, tree_col)
            p.fillRect(x - 2, y - th - 2, 5, 2, tree_col)
            p.fillRect(x - 1, y - th - 3, 3, 1, tree_col)
        return ys

    terrain(h * 0.60, (7, 4), (0.05, 0.13), col(0, .38, .24), 0, None, 0)
    ys = terrain(h * 0.68, (8, 5), (0.04, 0.11), col(0, .36, .17), max(w // 14, 3), col(0, .34, .12), 1)
    hx = int(w * 0.70)
    hy = ys[min(hx, w - 1)]
    p.fillRect(hx, hy - 8, 11, 8, col(0, .30, .10))
    p.fillRect(hx - 1, hy - 10, 13, 2, col(0, .30, .07))
    p.fillRect(hx + 2, hy - 5, 2, 2, col(-0.09, .95, .72))
    p.fillRect(hx + 7, hy - 5, 2, 2, col(-0.09, .95, .72))
    terrain(h * 0.80, (6, 3), (0.06, 0.17), col(0, .34, .10), max(w // 9, 4), col(0, .32, .07), 2)

    water_y = int(h * 0.86)
    wg = QLinearGradient(0, water_y, 0, h)
    wg.setColorAt(0.0, col(0, .40, .15))
    wg.setColorAt(1.0, col(0, .40, .07))
    p.fillRect(0, water_y, w, h - water_y, QBrush(wg))
    p.setOpacity(0.28)
    for yy in range(water_y, h, 2):
        p.fillRect(sx + rng.randint(-3, 3), yy, rng.randint(2, 6), 1, col(-0.10, .95, .80))
    p.setOpacity(1.0)
    p.end()
    return QPixmap.fromImage(
        img.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation))


class LandscapeArea(QWidget):
    def __init__(self):
        super().__init__()
        self.seed, self.dark, self.enabled = "#6750A4", True, True
        self._pix, self._key = None, None

    def configure(self, seed, dark, enabled):
        self.seed, self.dark, self.enabled = seed, dark, enabled
        self._key = None
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        if not self.enabled:
            p.fillRect(self.rect(), QColor(PALETTE["surface"]))
            return
        key = (self.width(), self.height(), self.seed, self.dark)
        if self._pix is None or key != self._key:
            self._pix = paint_landscape(self.width(), self.height(), self.seed, self.dark)
            self._key = key
        p.drawPixmap(0, 0, self._pix)
        surf = QColor(PALETTE["surface"])
        g = QLinearGradient(0, 0, 0, self.height())
        a, b, c = QColor(surf), QColor(surf), QColor(surf)
        a.setAlpha(110 if self.dark else 150)
        b.setAlpha(215)
        c.setAlpha(245)
        g.setColorAt(0.0, a)
        g.setColorAt(0.45, b)
        g.setColorAt(1.0, c)
        p.fillRect(self.rect(), QBrush(g))


# ---------- Анимированная кнопка ----------

def draw_icon(p, kind, c, s, fg, bg):
    p.save()
    p.translate(c)
    pen = QPen()
    pen.setColor(fg)
    pen.setWidthF(max(1.8, s * 0.16))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    if kind == "play":
        path = QPainterPath()
        path.moveTo(-s * 0.38, -s * 0.55)
        path.lineTo(-s * 0.38, s * 0.55)
        path.lineTo(s * 0.6, 0)
        path.closeSubpath()
        p.setBrush(fg)
        p.drawPath(path)
    elif kind == "dots":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fg)
        for dy in (-s * 0.7, 0.0, s * 0.7):
            p.drawEllipse(QPointF(0, dy), s * 0.16, s * 0.16)
    elif kind == "gear":
        r = s * 0.62
        p.drawEllipse(QPointF(0, 0), r, r)
        p.drawEllipse(QPointF(0, 0), r * 0.38, r * 0.38)
        pen.setWidthF(max(2.4, s * 0.24))
        p.setPen(pen)
        for i in range(8):
            p.save()
            p.rotate(i * 45)
            p.drawLine(QPointF(0, -r), QPointF(0, -r * 1.32))
            p.restore()
    elif kind == "arrow_right":
        p.drawPolyline(QPolygonF([QPointF(-s * .2, -s * .5), QPointF(s * .3, 0), QPointF(-s * .2, s * .5)]))
    elif kind == "plus":
        p.drawLine(QPointF(-s * .5, 0), QPointF(s * .5, 0))
        p.drawLine(QPointF(0, -s * .5), QPointF(0, s * .5))
    elif kind == "min":
        p.drawLine(QPointF(-s * .5, 0), QPointF(s * .5, 0))
    elif kind == "max":
        p.drawRoundedRect(QRectF(-s * .45, -s * .45, s * .9, s * .9), 2, 2)
    elif kind == "close":
        p.drawLine(QPointF(-s * .45, -s * .45), QPointF(s * .45, s * .45))
        p.drawLine(QPointF(-s * .45, s * .45), QPointF(s * .45, -s * .45))
    elif kind == "telegram":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fg)
        p.drawPolygon(QPolygonF([
            QPointF(-s * .75, -s * .05), QPointF(s * .8, -s * .62), QPointF(s * .45, s * .62),
            QPointF(-s * .05, s * .2), QPointF(-s * .28, s * .55), QPointF(-s * .3, s * .12)]))
    elif kind == "github":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fg)
        r = s * 0.62
        p.drawEllipse(QPointF(0, s * 0.08), r, r * 0.92)
        for sg in (-1, 1):
            p.drawPolygon(QPolygonF([
                QPointF(sg * r * .88, -r * .15), QPointF(sg * r * .78, -r * 1.15), QPointF(sg * r * .18, -r * .8)]))
        p.setBrush(bg)
        for sg in (-1, 1):
            p.drawEllipse(QPointF(sg * r * .33, s * 0.05), r * .14, r * .14)
    p.restore()


class AnimButton(QPushButton):
    """Кнопка с плавной анимацией наведения и нажатия."""

    def __init__(self, text="", kind="primary", icon=None, big=False, parent=None):
        super().__init__(text, parent)
        self.kind = kind
        self.icon_kind = icon
        self.big = big
        self._hover = 0.0
        self._press = 0.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self._ah = QPropertyAnimation(self, b"hoverLevel", self)
        self._ah.setDuration(170)
        self._ah.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._ap = QPropertyAnimation(self, b"pressLevel", self)
        self._ap.setDuration(120)
        self._ap.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _get_hover(self):
        return self._hover

    def _set_hover(self, v):
        self._hover = v
        self.update()

    def _get_press(self):
        return self._press

    def _set_press(self, v):
        self._press = v
        self.update()

    hoverLevel = Property(float, _get_hover, _set_hover)
    pressLevel = Property(float, _get_press, _set_press)

    def _go(self, anim, start, target):
        anim.stop()
        anim.setStartValue(start)
        anim.setEndValue(target)
        anim.start()

    def enterEvent(self, e):
        self._go(self._ah, self._hover, 1.0)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._go(self._ah, self._hover, 0.0)
        self._go(self._ap, self._press, 0.0)
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self._go(self._ap, self._press, 1.0)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self._go(self._ap, self._press, 0.0)
        super().mouseReleaseEvent(e)

    def changeEvent(self, e):
        super().changeEvent(e)
        self.update()

    def sizeHint(self):
        h = 62 if self.big else 44
        if not self.text():
            return QSize(44, 44)
        fm = QFontMetrics(self.font())
        w = fm.horizontalAdvance(self.text()) + (56 if self.big else 44)
        if self.icon_kind:
            w += 28
        return QSize(max(w, 64), h)

    def minimumSizeHint(self):
        return self.sizeHint()

    def _colors(self):
        P = PALETTE
        if not self.isEnabled():
            return QColor(P["surface_container_high"]), QColor(P["outline"])
        if self.kind == "ghost":
            base = QColor(P["surface_container_high"])
            base.setAlpha(170)
            hov = QColor(P["primary_container"])
            hov.setAlpha(240)
            bg = mix(base, hov, self._hover)
            fg = QColor(P["on_surface"])
        elif self.kind == "tonal":
            bg = mix(P["secondary_container"], P["primary_container"], self._hover)
            fg = QColor(P["on_secondary_container"])
        else:
            bg = mix(P["primary"], P["on_primary_container"], self._hover * 0.4)
            fg = QColor(P["on_primary"])
        return mix(bg, QColor(0, 0, 0, bg.alpha()), 0.2 * self._press), fg

    def paintEvent(self, e):
        bg, fg = self._colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        s = 1.0 - 0.06 * self._press
        p.translate(w / 2.0, h / 2.0)
        p.scale(s, s)
        p.translate(-w / 2.0, -h / 2.0)
        rect = QRectF(1, 1, w - 2, h - 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)

        font = QFont(self.font())
        font.setBold(True)
        if self.big:
            font.setPixelSize(19)
        p.setFont(font)
        fm = QFontMetrics(font)
        text = self.text()
        c = rect.center()
        isz = min(rect.height(), 44) * 0.38
        pen = QPen()
        pen.setColor(fg)
        p.setPen(pen)
        if text and self.icon_kind:
            tw = fm.horizontalAdvance(text)
            total = isz + 12 + tw
            x0 = c.x() - total / 2
            draw_icon(p, self.icon_kind, QPointF(x0 + isz / 2, c.y()), isz, fg, bg)
            p.setPen(pen)
            p.drawText(QRectF(x0 + isz + 12, rect.top(), tw + 4, rect.height()),
                       int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)
        elif text:
            p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), text)
        elif self.icon_kind:
            draw_icon(p, self.icon_kind, c, isz, fg, bg)
        p.end()


def btn(text, kind="primary", icon=None, big=False):
    return AnimButton(text, kind, icon, big)


# ---------- Всплывающее уведомление ----------

class Toast(QLabel):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("toast")
        self.hide()
        self.effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.effect)
        self.anim = QPropertyAnimation(self.effect, b"opacity", self)
        self.anim.setDuration(240)
        self.anim.finished.connect(self._after_anim)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._fade_out)

    def show_message(self, text):
        self.setText(text)
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()
        self.anim.stop()
        self.anim.setStartValue(self.effect.opacity() if self.isVisible() else 0.0)
        self.anim.setEndValue(1.0)
        self.anim.start()
        self.timer.start(3800)

    def reposition(self):
        par = self.parentWidget()
        if par:
            self.move(par.width() - self.width() - 28, par.height() - self.height() - 28)

    def _fade_out(self):
        self.anim.stop()
        self.anim.setStartValue(self.effect.opacity())
        self.anim.setEndValue(0.0)
        self.anim.start()

    def _after_anim(self):
        if self.effect.opacity() < 0.05:
            self.hide()


# ---------- Достижения ----------

def max_playtime(cfg):
    return max([i.get("playtime", 0) for i in cfg["instances"]] or [0])


def total_playtime(cfg):
    return sum(i.get("playtime", 0) for i in cfg["instances"])


ACHIEVEMENTS = [
    ("launch_1", "Первый запуск", "Запусти игру через лаунчер", lambda c: c["stats"]["launches"], 1, "n"),
    ("play_1", "Разминка", "Наиграй 1 час на одной сборке", max_playtime, 1 * 3600, "h"),
    ("play_5", "Втянулся", "Наиграй 5 часов на одной сборке", max_playtime, 5 * 3600, "h"),
    ("play_10", "Постоянный игрок", "Наиграй 10 часов на одной сборке", max_playtime, 10 * 3600, "h"),
    ("play_50", "Ветеран", "Наиграй 50 часов на одной сборке", max_playtime, 50 * 3600, "h"),
    ("play_100", "Легенда", "Наиграй 100 часов на одной сборке", max_playtime, 100 * 3600, "h"),
    ("inst_1", "Первая сборка", "Создай 1 сборку", lambda c: len(c["instances"]), 1, "n"),
    ("inst_3", "Коллекционер", "Создай 3 сборки", lambda c: len(c["instances"]), 3, "n"),
    ("inst_5", "Архитектор", "Создай 5 сборок", lambda c: len(c["instances"]), 5, "n"),
    ("inst_10", "Мастер сборок", "Создай 10 сборок", lambda c: len(c["instances"]), 10, "n"),
    ("mod_1", "Первый мод", "Установи мод из каталога", lambda c: c["stats"]["mods_installed"], 1, "n"),
    ("acc_2", "Двойная жизнь", "Добавь 2 аккаунта", lambda c: len(c["accounts"]), 2, "n"),
]


# ---------- Потоки ----------

class FuncThread(QThread):
    done = Signal(str)
    error = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(str(self.fn()))
        except Exception as e:
            self.error.emit(f"Ошибка: {e}")


class IconLoaderThread(QThread):
    loaded = Signal(int, int, bytes)

    def __init__(self, gen, urls):
        super().__init__()
        self.gen = gen
        self.urls = urls

    def run(self):
        for row, url in self.urls:
            try:
                self.loaded.emit(self.gen, row, cached_download(url))
            except Exception:
                pass


class VersionsThread(QThread):
    done = Signal(list, str)

    def run(self):
        data = None
        cache = os.path.join(CACHE_DIR, "version_manifest.json")
        try:
            r = requests.get(MOJANG_MANIFEST, headers=HEADERS, timeout=15)
            r.raise_for_status()
            data = r.json()
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(cache, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except Exception:
            try:
                with open(cache, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = None
        out, latest = [], ""
        if data:
            out = [(v["id"], v["type"]) for v in data["versions"]]
            latest = data.get("latest", {}).get("release", "")
        self.done.emit(out, latest)


class SkinThread(QThread):
    done = Signal(bytes)

    def __init__(self, name):
        super().__init__()
        self.name = name

    def run(self):
        data = b""
        try:
            r = requests.get(f"https://skinsystem.ely.by/skins/{self.name}.png", headers=HEADERS, timeout=10)
            if r.status_code == 200:
                data = r.content
        except Exception:
            pass
        self.done.emit(data)


class ElyLoginThread(QThread):
    done = Signal(dict)
    error = Signal(str)

    def __init__(self, username, password):
        super().__init__()
        self.username = username
        self.password = password

    def run(self):
        try:
            client_token = uuid.uuid4().hex
            r = requests.post(
                f"{ELY_AUTH}/authenticate",
                json={"username": self.username, "password": self.password,
                      "clientToken": client_token, "requestUser": True},
                headers=HEADERS, timeout=15,
            )
            data = r.json()
            if r.status_code != 200:
                msg = data.get("errorMessage", "неизвестная ошибка")
                if "two factor" in msg.lower():
                    msg = "включена двухфакторная защита. Введи пароль в формате «пароль:код_из_приложения»"
                raise Exception(msg)
            profile = data["selectedProfile"]
            raw = profile["id"]
            dashed = f"{raw[0:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:]}"
            self.done.emit({"accessToken": data["accessToken"], "clientToken": client_token,
                            "name": profile["name"], "uuid": dashed})
        except Exception as e:
            self.error.emit(f"Ошибка входа Ely.by: {e}")


class GameTask(QThread):
    """Общая часть запуска и починки игры: установка версии и загрузчика."""
    status = Signal(str)
    progress = Signal(int)
    maximum = Signal(int)
    log = Signal(str)

    def __init__(self, inst, cfg):
        super().__init__()
        self.inst = inst
        self.cfg = cfg

    def callback(self):
        return {
            "setStatus": lambda text: self.status.emit(text),
            "setProgress": lambda value: self.progress.emit(value),
            "setMax": lambda value: self.maximum.emit(value),
        }

    def prepare_game(self):
        """Ставит (или проверяет и докачивает) игру и загрузчик. Возвращает id версии."""
        cb = self.callback()
        version = self.inst["version"]
        loader = self.inst["loader"]
        lib = minecraft_launcher_lib

        if loader == "Сборка":
            try:
                lib.install.install_minecraft_version(self.inst["launch_id"], MINECRAFT_DIR, callback=cb)
            except Exception as e:
                self.log.emit(f"Проверка файлов сборки пропущена: {e}")
            return self.inst["launch_id"]

        if loader == "Fabric":
            self.status.emit("Установка Fabric...")
            lib.fabric.install_fabric(version, MINECRAFT_DIR, callback=cb)
            for v in lib.utils.get_installed_versions(MINECRAFT_DIR):
                if v["id"].startswith("fabric-loader") and v["id"].endswith("-" + version):
                    return v["id"]
            raise Exception("Не удалось найти установленный Fabric")

        self.status.emit("Проверка и скачивание игры...")
        lib.install.install_minecraft_version(version, MINECRAFT_DIR, callback=cb)

        if loader == "Forge":
            forge_version = lib.forge.find_forge_version(version)
            if forge_version is None:
                raise Exception(f"Для Minecraft {version} нет Forge")
            if lib.forge.supports_automatic_install(forge_version):
                self.status.emit("Установка Forge (может занять несколько минут)...")
                lib.forge.install_forge_version(forge_version, MINECRAFT_DIR, callback=cb)
                return lib.forge.forge_to_installed_version(forge_version)
            self.log.emit(f"Forge {forge_version}: используется собственная установка (старый формат)")
            return install_legacy_forge(forge_version, self.status.emit, self.log.emit)

        if loader == "OptiFine":
            for v in lib.utils.get_installed_versions(MINECRAFT_DIR):
                if "optifine" in v["id"].lower() and v["id"].startswith(version + "-"):
                    return v["id"]
            raise Exception(
                f"OptiFine для {version} не установлен. Открой вкладку «Сборки» и нажми "
                "«Установить OptiFine (.jar)»")
        return version


class LaunchThread(GameTask):
    account_updated = Signal(str, dict)
    game_started = Signal()
    game_finished = Signal(str, int, int)   # название сборки, код выхода, секунд игры

    def __init__(self, inst, cfg, acct, join=None):
        super().__init__(inst, cfg)
        self.acct = acct
        self.join = join

    def ensure_authlib(self):
        if os.path.exists(AUTHLIB_PATH):
            return
        self.status.emit("Скачиваю authlib-injector...")
        info = requests.get(AUTHLIB_LATEST, headers=HEADERS, timeout=15).json()
        data = requests.get(info["download_url"], headers=HEADERS, timeout=60)
        data.raise_for_status()
        with open(AUTHLIB_PATH, "wb") as f:
            f.write(data.content)

    def refresh_ely(self):
        a = self.acct
        if not a.get("accessToken"):
            raise Exception("Войди через Ely.by заново на вкладке «Аккаунты»")
        self.status.emit("Проверяю сессию Ely.by...")
        r = requests.post(f"{ELY_AUTH}/refresh",
                          json={"accessToken": a["accessToken"], "clientToken": a["clientToken"]},
                          headers=HEADERS, timeout=15)
        if r.status_code != 200:
            raise Exception("Сессия Ely.by истекла, войди заново на вкладке «Аккаунты»")
        token = r.json()["accessToken"]
        self.account_updated.emit(a["id"], {"accessToken": token})
        return token

    def run(self):
        try:
            jvm_args = [f"-Xmx{self.cfg['ram_gb']}G"] + self.cfg.get("jvm_args", "").split()
            a = self.acct
            if a["type"] == "ely":
                token = self.refresh_ely()
                self.ensure_authlib()
                username, user_uuid = a["name"], a["uuid"]
                jvm_args.append(f"-javaagent:{AUTHLIB_PATH}={ELY_AUTHLIB_URL}")
            else:
                username, user_uuid, token = a["name"], offline_uuid(a["name"]), ""

            launch_id = self.prepare_game()

            java = self.cfg.get("java_path") or ensure_java(
                self.inst["version"] or launch_id, self.callback(), self.status.emit)

            game_dir = instance_dir(self.inst)
            os.makedirs(game_dir, exist_ok=True)
            options = {"username": username, "uuid": user_uuid, "token": token,
                       "jvmArguments": jvm_args, "gameDirectory": game_dir}
            if java:
                options["executablePath"] = java
            if self.cfg.get("res_w", 0) > 0 and self.cfg.get("res_h", 0) > 0:
                options["customResolution"] = True
                options["resolutionWidth"] = str(self.cfg["res_w"])
                options["resolutionHeight"] = str(self.cfg["res_h"])
            if self.join:
                options["server"] = self.join[0]
                options["port"] = str(self.join[1])

            command = minecraft_launcher_lib.command.get_minecraft_command(launch_id, MINECRAFT_DIR, options)
            self.status.emit("Игра запущена!")
            self.game_started.emit()
            started = time.time()
            proc = subprocess.Popen(
                command, cwd=game_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for line in proc.stdout:
                self.log.emit(line.rstrip())
            code = proc.wait()
            self.game_finished.emit(self.inst["name"], code, int(time.time() - started))
        except Exception as e:
            self.log.emit(traceback.format_exc())
            self.status.emit(f"Ошибка: {e}")


class RepairThread(GameTask):
    done = Signal(str)

    def run(self):
        try:
            self.status.emit("Проверка файлов игры...")
            self.prepare_game()
            self.log.emit("Файлы игры проверены, недостающие библиотеки докачаны.")
            self.status.emit("Проверка модов и ресурсов...")
            report = check_content_integrity(instance_dir(self.inst), self.log.emit)
            self.log.emit(report)
            self.done.emit("Проверка завершена. " + report)
        except Exception as e:
            self.log.emit(traceback.format_exc())
            self.done.emit(f"Ошибка проверки: {e}")


class SearchThread(QThread):
    done = Signal(list)
    error = Signal(str)

    def __init__(self, query, project_type, loader=None, version=None):
        super().__init__()
        self.query = query
        self.project_type = project_type
        self.loader = loader
        self.version = version

    def run(self):
        try:
            facets = [[f"project_type:{self.project_type}"]]
            if self.loader:
                facets.append([f"categories:{self.loader}"])
            if self.version:
                facets.append([f"versions:{self.version}"])
            r = requests.get(f"{MODRINTH}/search",
                             params={"query": self.query, "facets": json.dumps(facets), "limit": 20},
                             headers=HEADERS, timeout=15)
            r.raise_for_status()
            self.done.emit(r.json()["hits"])
        except Exception as e:
            self.error.emit(f"Ошибка поиска: {e}")


class InstallModThread(QThread):
    status = Signal(str)

    def __init__(self, project_id, title, version, loader, target_dir):
        super().__init__()
        self.project_id = project_id
        self.title = title
        self.version = version
        self.loader = loader
        self.target_dir = target_dir
        self.installed = []
        self.missing = []

    def install_project(self, pid, depth, seen):
        if pid in seen or depth > 3:
            return True
        seen.add(pid)
        params = {}
        if self.version:
            params["game_versions"] = json.dumps([self.version])
        if self.loader:
            params["loaders"] = json.dumps([self.loader])
        r = requests.get(f"{MODRINTH}/project/{pid}/version", params=params, headers=HEADERS, timeout=15)
        r.raise_for_status()
        versions = r.json()
        if not versions:
            self.missing.append(pid)
            return False
        ver = versions[0]
        files = ver["files"]
        f = next((x for x in files if x.get("primary")), files[0])
        path = os.path.join(self.target_dir, f["filename"])
        if not os.path.exists(path):
            self.status.emit(f"Скачиваю {f['filename']}...")
            sha = download_verified(f["url"], path, f.get("hashes", {}).get("sha1"))
            record_meta(self.target_dir, f["filename"], f["url"], sha)
        self.installed.append(f["filename"])
        if self.loader:
            for dep in ver.get("dependencies", []):
                if dep.get("dependency_type") == "required" and dep.get("project_id"):
                    self.install_project(dep["project_id"], depth + 1, seen)
        return True

    def run(self):
        try:
            os.makedirs(self.target_dir, exist_ok=True)
            self.status.emit(f"Ищу файл {self.title}...")
            if not self.install_project(self.project_id, 0, set()):
                self.status.emit(f"Нет версии «{self.title}» для этой сборки")
                return
            text = "Установлено: " + ", ".join(self.installed)
            if self.missing:
                text += f" (не нашлись зависимости: {len(self.missing)})"
            self.status.emit(text)
        except Exception as e:
            self.status.emit(f"Ошибка установки: {e}")


class UpdateModsThread(QThread):
    status = Signal(str)

    def __init__(self, folder, loader, version):
        super().__init__()
        self.folder = folder
        self.loader = loader
        self.version = version

    def run(self):
        try:
            files = {}
            for name in os.listdir(self.folder):
                if name.lower().endswith(".jar"):
                    path = os.path.join(self.folder, name)
                    files[sha1_of(path)] = path
            if not files:
                self.status.emit("В сборке нет включённых модов")
                return
            self.status.emit(f"Проверяю обновления для {len(files)} мод(ов)...")
            r = requests.post(f"{MODRINTH}/version_files/update",
                              json={"hashes": list(files), "algorithm": "sha1",
                                    "loaders": [self.loader], "game_versions": [self.version]},
                              headers=HEADERS, timeout=30)
            r.raise_for_status()
            latest = r.json()
            updated = 0
            for old_hash, ver in latest.items():
                vfiles = ver["files"]
                f = next((x for x in vfiles if x.get("primary")), vfiles[0])
                if f["hashes"].get("sha1") == old_hash:
                    continue
                self.status.emit(f"Обновляю до {f['filename']}...")
                new_path = os.path.join(self.folder, f["filename"])
                sha = download_verified(f["url"], new_path, f["hashes"].get("sha1"))
                record_meta(self.folder, f["filename"], f["url"], sha)
                old_path = files[old_hash]
                if os.path.abspath(old_path) != os.path.abspath(new_path):
                    os.remove(old_path)
                updated += 1
            unknown = len(files) - len(latest)
            text = f"Обновлено модов: {updated}" if updated else "Все моды актуальны"
            if unknown > 0:
                text += f" · не найдено на Modrinth: {unknown}"
            self.status.emit(text)
        except Exception as e:
            self.status.emit(f"Ошибка обновления: {e}")


class MrpackThread(QThread):
    status = Signal(str)
    progress = Signal(int)
    maximum = Signal(int)
    done = Signal(dict)
    error = Signal(str)

    def __init__(self, existing_names, project_id=None, title="", path=None, icon_url=None):
        super().__init__()
        self.existing = set(existing_names)
        self.project_id = project_id
        self.title = title
        self.path = path
        self.icon_url = icon_url

    def run(self):
        tmp_path = None
        try:
            callback = {
                "setStatus": lambda text: self.status.emit(text),
                "setProgress": lambda value: self.progress.emit(value),
                "setMax": lambda value: self.maximum.emit(value),
            }
            path = self.path
            if self.project_id:
                self.status.emit(f"Ищу последнюю версию сборки {self.title}...")
                r = requests.get(f"{MODRINTH}/project/{self.project_id}/version", headers=HEADERS, timeout=15)
                r.raise_for_status()
                versions = r.json()
                if not versions:
                    raise Exception("у сборки нет доступных версий")
                files = [x for x in versions[0]["files"] if x["filename"].endswith(".mrpack")]
                if not files:
                    raise Exception("в этой версии нет файла .mrpack")
                f = next((x for x in files if x.get("primary")), files[0])
                self.status.emit(f"Скачиваю {f['filename']}...")
                fd, tmp_path = tempfile.mkstemp(suffix=".mrpack")
                os.close(fd)
                download_file(f["url"], tmp_path)
                path = tmp_path

            info = minecraft_launcher_lib.mrpack.get_mrpack_information(path)
            base = info.get("name") or self.title or "Сборка"
            name, n = base, 2
            while name in self.existing:
                name = f"{base} ({n})"
                n += 1
            inst = {"name": name, "version": info.get("minecraftVersion", ""), "loader": "Сборка"}

            self.status.emit("Установка сборки (игра, загрузчик, моды)...")
            minecraft_launcher_lib.mrpack.install_mrpack(
                path, MINECRAFT_DIR, modpack_directory=instance_dir(inst), callback=callback)
            inst["launch_id"] = minecraft_launcher_lib.mrpack.get_mrpack_launch_version(path)
            if self.icon_url:
                try:
                    os.makedirs(instance_dir(inst), exist_ok=True)
                    with open(os.path.join(instance_dir(inst), "nexus_icon.img"), "wb") as f:
                        f.write(cached_download(self.icon_url))
                except Exception:
                    pass
            self.done.emit(inst)
        except Exception as e:
            self.error.emit(f"Ошибка установки сборки: {e}")
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass


class OptiFinePrepThread(QThread):
    done = Signal(str)
    error = Signal(str)

    def __init__(self, mc_version):
        super().__init__()
        self.mc_version = mc_version

    def run(self):
        try:
            minecraft_launcher_lib.install.install_minecraft_version(self.mc_version, MINECRAFT_DIR)
            profiles = os.path.join(MINECRAFT_DIR, "launcher_profiles.json")
            if not os.path.exists(profiles):
                with open(profiles, "w", encoding="utf-8") as f:
                    json.dump({"profiles": {}, "version": 3}, f)
            self.done.emit(self.mc_version)
        except Exception as e:
            self.error.emit(f"Ошибка: {e}")


# ---------- Интерфейс: мелкие помощники ----------

def make_card():
    card = QFrame()
    card.setObjectName("card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(24, 22, 24, 22)
    lay.setSpacing(12)
    return card, lay


def make_hcard():
    card = QFrame()
    card.setObjectName("card")
    lay = QHBoxLayout(card)
    lay.setContentsMargins(18, 14, 18, 14)
    lay.setSpacing(14)
    return card, lay


def label(text, name=None):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    return lb


def page_layout(page):
    lay = QVBoxLayout(page)
    lay.setContentsMargins(28, 4, 28, 22)
    lay.setSpacing(14)
    return lay


def scrollable(page):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(page)
    return area


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w:
            w.deleteLater()
        elif item.layout():
            clear_layout(item.layout())


class ClickFrame(QFrame):
    clicked = Signal()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)


# ---------- Главное окно ----------

class NexusLauncher(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("root")
        self.setWindowTitle("NexusLauncher")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.resize(1150, 800)
        self.setMinimumSize(980, 700)
        if os.path.exists(LOGO_PATH):
            self.setWindowIcon(QIcon(LOGO_PATH))

        self.cfg = load_config()
        self.hits = []
        self.pack_hits = []
        self.all_versions = []
        self.latest_release = ""
        self._threads = []
        self.pack_busy = False
        self.game_running = False
        self._closing = False
        self._auto_repair_done = False
        self.local_ip = ""
        self.public_ip = ""
        self.lan_port = 0

        PALETTE.update(make_palette(self.cfg["seed_color"], self.cfg["theme"] == "dark"))

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self.build_sidebar())

        self.scene = LandscapeArea()
        outer.addWidget(self.scene, 1)
        col = QVBoxLayout(self.scene)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addLayout(self.build_titlebar())

        self.stack = QStackedWidget()
        for page in (self.build_home_page(), self.build_accounts_page(), self.build_instances_page(),
                     self.build_catalog_page(), self.build_mods_page(), self.build_multiplayer_page(),
                     self.build_console_page(), self.build_achievements_page(), self.build_settings_page()):
            self.stack.addWidget(page)
        col.addWidget(self.stack, 1)

        self.toast = Toast(self)
        self.grip = QSizeGrip(self)
        self.grip.setFixedSize(16, 16)

        self.nav.currentRowChanged.connect(self.on_nav)
        self.nav.setCurrentRow(ROW_HOME)

        self.apply_theme()
        self.populate_versions()
        self.refresh_instances()
        self.refresh_accounts()
        self.check_achievements(silent=True)

        self.version_timer = QTimer(self)
        self.version_timer.setInterval(30 * 60 * 1000)
        self.version_timer.timeout.connect(self.fetch_versions)
        self.version_timer.start()
        self.fetch_versions()

    # --- окно ---

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.grip.move(self.width() - 16, self.height() - 16)
        self.grip.raise_()
        if self.toast.isVisible():
            self.toast.reposition()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() < 56 and not self.isMaximized():
            handle = self.windowHandle()
            if handle:
                handle.startSystemMove()
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.position().y() < 56:
            self.toggle_max()
        else:
            super().mouseDoubleClickEvent(e)

    def toggle_max(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def closeEvent(self, e):
        if self.game_running:   # игра идёт: прячем окно и выходим, когда игра закроется
            self._closing = True
            self.hide()
            e.ignore()
            return
        super().closeEvent(e)

    # --- боковая панель и заголовок ---

    def build_sidebar(self):
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(224)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(14, 18, 14, 14)
        lay.setSpacing(10)

        row = QHBoxLayout()
        row.setContentsMargins(6, 0, 0, 6)
        if os.path.exists(LOGO_PATH):
            logo = QLabel()
            logo.setPixmap(QIcon(LOGO_PATH).pixmap(44, 44))
            row.addWidget(logo)
        row.addWidget(label("Nexus", "title"))
        row.addStretch()
        lay.addLayout(row)

        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        for name in NAV_ITEMS:
            self.nav.addItem(name)
        lay.addWidget(self.nav, 1)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(6, 0, 0, 0)
        bottom.addWidget(label(f"Версия {APP_VERSION}", "subtitle"))
        bottom.addStretch()
        for icon, url, tip in (("telegram", TELEGRAM_URL, "Telegram"), ("github", GITHUB_URL, "GitHub")):
            b = btn("", "ghost", icon)
            b.setFixedSize(34, 34)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, u=url: open_url(u))
            bottom.addWidget(b)
        lay.addLayout(bottom)
        return side

    def build_titlebar(self):
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 10, 14, 0)
        bar.addStretch()
        for icon, fn, tip in (("min", self.showMinimized, "Свернуть"),
                              ("max", self.toggle_max, "Развернуть"),
                              ("close", self.close, "Закрыть")):
            b = btn("", "ghost", icon)
            b.setFixedSize(38, 38)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            bar.addWidget(b)
        return bar

    # --- общие помощники ---

    def run_thread(self, t):
        self._threads.append(t)
        t.finished.connect(lambda: self._threads.remove(t) if t in self._threads else None)
        t.start()

    def say(self, text):
        self.toast.show_message(text)

    def on_nav(self, row):
        self.stack.setCurrentIndex(ROW_TO_PAGE[row])
        if row in (ROW_MODS, ROW_PACKS):
            self.kind_box.setCurrentIndex(0 if row == ROW_MODS else 1)
            self.refresh_mods_page()
        elif row == ROW_ACH:
            self.refresh_achievements()

    def current_instance(self):
        for inst in self.cfg["instances"]:
            if inst["name"] == self.cfg["selected"]:
                return inst
        return self.cfg["instances"][0] if self.cfg["instances"] else None

    def active_account(self):
        for a in self.cfg["accounts"]:
            if a["id"] == self.cfg["active_account"]:
                return a
        return self.cfg["accounts"][0]

    # ---------- страницы ----------

    def build_home_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(34, 6, 28, 22)
        lay.setSpacing(12)

        lay.addWidget(label("Добро пожаловать", "hero"))
        self.hero2 = label("", "hero")
        lay.addWidget(self.hero2)
        lay.addWidget(label("Погружайся в мир Minecraft\nи создавай свою историю.", "subtitle"))
        lay.addStretch(1)

        mid = QHBoxLayout()
        mid.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(12)

        play_row = QHBoxLayout()
        play_row.setSpacing(10)
        self.play_btn = btn("Играть", "primary", "play", big=True)
        self.play_btn.setFixedSize(230, 62)
        self.play_btn.clicked.connect(lambda: self.play_instance(self.current_instance()))
        play_row.addWidget(self.play_btn)
        self.folder_btn = btn("", "ghost", "gear")
        self.folder_btn.setFixedSize(46, 46)
        self.folder_btn.setToolTip("Открыть папку выбранной сборки")
        self.folder_btn.clicked.connect(lambda: self.open_instance_folder(self.current_instance()))
        play_row.addWidget(self.folder_btn)
        self.instance_box = QComboBox()
        self.instance_box.setMinimumWidth(190)
        self.instance_box.currentIndexChanged.connect(self.on_instance_changed)
        play_row.addWidget(self.instance_box, 1)
        left.addLayout(play_row)

        self.instance_info = label("", "subtitle")
        self.instance_info.setWordWrap(True)
        left.addWidget(self.instance_info)
        self.bar = QProgressBar()
        left.addWidget(self.bar)
        self.status_label = label("Готов к запуску", "subtitle")
        self.status_label.setWordWrap(True)
        left.addWidget(self.status_label)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        c1, l1 = make_hcard()
        ic = QLabel()
        ic.setPixmap(cube_pixmap(*LOADER_COLORS["Vanilla"], size=48))
        l1.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(label("Последняя версия", "subtitle"))
        self.latest_label = label("—", "bignum")
        col.addWidget(self.latest_label)
        l1.addLayout(col, 1)
        b1 = btn("", "tonal", "plus")
        b1.setFixedSize(42, 42)
        b1.setToolTip("Создать сборку с этой версией")
        b1.clicked.connect(self.new_instance_from_latest)
        l1.addWidget(b1)
        cards.addWidget(c1, 1)

        c2, l2 = make_hcard()
        col2 = QVBoxLayout()
        col2.setSpacing(0)
        col2.addWidget(label("Время в игре", "subtitle"))
        self.progress_total = label("0 мин", "bignum")
        col2.addWidget(self.progress_total)
        self.progress_sub = label("", "subtitle")
        col2.addWidget(self.progress_sub)
        l2.addLayout(col2, 1)
        b2 = btn("", "tonal", "arrow_right")
        b2.setFixedSize(42, 42)
        b2.setToolTip("Открыть достижения")
        b2.clicked.connect(lambda: self.nav.setCurrentRow(ROW_ACH))
        l2.addWidget(b2)
        cards.addWidget(c2, 1)
        left.addLayout(cards)
        mid.addLayout(left, 1)

        skin_card, sl = make_card()
        skin_card.setFixedWidth(250)
        self.skin_view = SkinViewer()
        sl.addWidget(self.skin_view)
        self.skin_name = label("", "section")
        self.skin_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sl.addWidget(self.skin_name)
        self.account_box = QComboBox()
        self.account_box.currentIndexChanged.connect(self.on_account_box)
        sl.addWidget(self.account_box)
        self.skin_hint = label("Потяни, чтобы повернуть", "subtitle")
        self.skin_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.skin_hint.setWordWrap(True)
        sl.addWidget(self.skin_hint)
        mid.addWidget(skin_card, 0, Qt.AlignmentFlag.AlignBottom)
        lay.addLayout(mid)

        lay.addWidget(label("Ваши сборки", "section"))
        self.cards_scroll = QScrollArea()
        self.cards_scroll.setFixedHeight(126)
        self.cards_scroll.setWidgetResizable(True)
        self.cards_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        self.cards_layout = QHBoxLayout(host)
        self.cards_layout.setContentsMargins(0, 0, 0, 8)
        self.cards_layout.setSpacing(12)
        self.cards_scroll.setWidget(host)
        lay.addWidget(self.cards_scroll)
        return page

    def build_accounts_page(self):
        page = QWidget()
        lay = page_layout(page)
        lay.addWidget(label("Аккаунты", "title"))
        lay.addWidget(label("Добавь несколько аккаунтов и переключайся между ними. Активный аккаунт "
                            "также выбирается на главной, под скином.", "subtitle"))

        card0, c0 = make_card()
        c0.addWidget(label("Твои аккаунты", "section"))
        self.acc_list = QListWidget()
        self.acc_list.setObjectName("modlist")
        self.acc_list.setMinimumHeight(150)
        c0.addWidget(self.acc_list)
        row = QHBoxLayout()
        b = btn("Сделать активным", "tonal")
        b.clicked.connect(self.set_active_selected)
        row.addWidget(b)
        b = btn("Удалить", "tonal")
        b.clicked.connect(self.delete_account)
        row.addWidget(b)
        row.addStretch()
        c0.addLayout(row)
        lay.addWidget(card0)

        card1, c1 = make_card()
        c1.addWidget(label("Добавить вход по нику", "section"))
        c1.addWidget(label("Без проверки. Подходит для одиночной игры и серверов в офлайн-режиме.", "subtitle"))
        self.nick_input = QLineEdit()
        self.nick_input.setPlaceholderText("Никнейм")
        self.nick_input.returnPressed.connect(self.add_offline)
        c1.addWidget(self.nick_input)
        b1 = btn("Добавить аккаунт")
        b1.clicked.connect(self.add_offline)
        c1.addWidget(b1, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(card1)

        card2, c2 = make_card()
        c2.addWidget(label("Добавить аккаунт Ely.by", "section"))
        c2.addWidget(label("Скины и серверы Ely.by. Пароль не сохраняется, хранится только токен.", "subtitle"))
        self.ely_login = QLineEdit()
        self.ely_login.setPlaceholderText("Ник или e-mail")
        c2.addWidget(self.ely_login)
        self.ely_pass = QLineEdit()
        self.ely_pass.setPlaceholderText("Пароль")
        self.ely_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.ely_pass.returnPressed.connect(self.login_ely)
        c2.addWidget(self.ely_pass)
        self.ely_btn = btn("Войти и добавить")
        self.ely_btn.clicked.connect(self.login_ely)
        c2.addWidget(self.ely_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.ely_status = label("", "subtitle")
        self.ely_status.setWordWrap(True)
        c2.addWidget(self.ely_status)
        lay.addWidget(card2)
        lay.addStretch()
        return scrollable(page)

    def build_instances_page(self):
        page = QWidget()
        lay = page_layout(page)
        lay.addWidget(label("Сборки", "title"))
        lay.addWidget(label("Каждая сборка — отдельная папка с модами, мирами и настройками.", "subtitle"))

        self.inst_list = QListWidget()
        self.inst_list.setObjectName("modlist")
        self.inst_list.setIconSize(QSize(40, 40))
        lay.addWidget(self.inst_list, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        for text, tip, fn in [
            ("Папка", "Открыть папку сборки", self.open_instance_folder),
            ("Дублировать", "Создать копию сборки", self.clone_instance),
            ("Починить", "Проверить файлы игры и модов, докачать недостающее", self.repair_instance),
            ("Бэкап миров", "Сохранить архив с мирами", self.backup_worlds),
            ("Экспорт", "Упаковать сборку в ZIP, чтобы поделиться", self.export_instance),
            ("Удалить", "Удалить сборку", self.delete_instance),
        ]:
            b = btn(text, "tonal")
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, f=fn: self.with_selected(f))
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)

        card, cl = make_card()
        cl.addWidget(label("Создать свою сборку", "section"))
        self.new_name = QLineEdit()
        self.new_name.setPlaceholderText("Название сборки")
        cl.addWidget(self.new_name)
        r1 = QHBoxLayout()
        self.filter_box = QComboBox()
        self.filter_box.addItems(["Релизы", "Снапшоты", "Старые (beta/alpha)", "Все"])
        self.filter_box.currentIndexChanged.connect(self.populate_versions)
        r1.addWidget(self.filter_box, 1)
        self.new_version = QComboBox()
        r1.addWidget(self.new_version, 1)
        self.new_loader = QComboBox()
        self.new_loader.addItems(LOADERS)
        r1.addWidget(self.new_loader, 1)
        cl.addLayout(r1)
        r2 = QHBoxLayout()
        b = btn("Создать")
        b.clicked.connect(self.create_instance)
        r2.addWidget(b)
        b = btn("Импорт .mrpack", "tonal")
        b.clicked.connect(self.import_mrpack)
        r2.addWidget(b)
        b = btn("Установить OptiFine (.jar)", "tonal")
        b.clicked.connect(self.install_optifine)
        r2.addWidget(b)
        r2.addStretch()
        cl.addLayout(r2)
        self.list_status = label("", "subtitle")
        self.list_status.setWordWrap(True)
        cl.addWidget(self.list_status)
        lay.addWidget(card)
        return page

    def build_catalog_page(self):
        page = QWidget()
        lay = page_layout(page)
        lay.addWidget(label("Каталог сборок", "title"))
        lay.addWidget(label("Готовые сборки с Modrinth. Установятся как новая сборка.", "subtitle"))
        row = QHBoxLayout()
        self.pack_search = QLineEdit()
        self.pack_search.setPlaceholderText("Название сборки, например fabulously optimized")
        self.pack_search.returnPressed.connect(self.search_packs)
        row.addWidget(self.pack_search)
        b = btn("Поиск")
        b.clicked.connect(self.search_packs)
        row.addWidget(b)
        lay.addLayout(row)

        self.pack_list = QListWidget()
        self.pack_list.setObjectName("modlist")
        self.pack_list.setIconSize(QSize(48, 48))
        lay.addWidget(self.pack_list, 1)
        self.pack_install_btn = btn("Установить выбранную сборку")
        self.pack_install_btn.clicked.connect(self.install_pack)
        lay.addWidget(self.pack_install_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.pack_bar = QProgressBar()
        lay.addWidget(self.pack_bar)
        self.pack_status = label("", "subtitle")
        self.pack_status.setWordWrap(True)
        lay.addWidget(self.pack_status)
        return page

    def build_mods_page(self):
        page = QWidget()
        lay = page_layout(page)
        lay.setSpacing(10)
        self.mods_title = label("Моды", "title")
        lay.addWidget(self.mods_title)
        self.mods_header = label("", "subtitle")
        self.mods_header.setWordWrap(True)
        lay.addWidget(self.mods_header)

        row = QHBoxLayout()
        self.kind_box = QComboBox()
        self.kind_box.addItems(list(KINDS))
        self.kind_box.currentIndexChanged.connect(self.on_kind_changed)
        row.addWidget(self.kind_box, 1)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Название, например sodium")
        self.search_input.returnPressed.connect(self.search_mods)
        row.addWidget(self.search_input, 3)
        b = btn("Поиск")
        b.clicked.connect(self.search_mods)
        row.addWidget(b)
        lay.addLayout(row)

        self.mod_list = QListWidget()
        self.mod_list.setObjectName("modlist")
        self.mod_list.setIconSize(QSize(44, 44))
        lay.addWidget(self.mod_list, 1)
        b = btn("Установить выбранное (с зависимостями)")
        b.clicked.connect(self.install_mod)
        lay.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        self.mods_status = label("", "subtitle")
        self.mods_status.setWordWrap(True)
        lay.addWidget(self.mods_status)

        lay.addWidget(label("Установлено в этой сборке", "section"))
        self.installed_list = QListWidget()
        self.installed_list.setObjectName("modlist")
        lay.addWidget(self.installed_list, 1)
        row2 = QHBoxLayout()
        self.toggle_btn = btn("Вкл/выкл мод", "tonal")
        self.toggle_btn.clicked.connect(self.toggle_mod)
        row2.addWidget(self.toggle_btn)
        self.update_btn = btn("Обновить моды", "tonal")
        self.update_btn.clicked.connect(self.update_mods)
        row2.addWidget(self.update_btn)
        b = btn("Удалить", "tonal")
        b.clicked.connect(self.remove_mod)
        row2.addWidget(b)
        b = btn("Открыть папку", "tonal")
        b.clicked.connect(self.open_content_folder)
        row2.addWidget(b)
        row2.addStretch()
        lay.addLayout(row2)
        return page

    def build_multiplayer_page(self):
        page = QWidget()
        lay = page_layout(page)
        lay.addWidget(label("Мультиплеер", "title"))
        lay.addWidget(label("Играй с другом в свой мир. Если вы оба используете NexusLauncher, "
                            "друг подключится по коду приглашения в один клик.", "subtitle"))

        card, cl = make_card()
        cl.addWidget(label("Я хозяин мира", "section"))
        help1 = label("1. Запусти игру и зайди в свой мир.\n"
                      "2. Нажми Esc → «Открыть для сети» → «Открыть мир для сети». Лаунчер сам увидит порт.\n"
                      "3. Нажми «Узнать мой IP», выбери адрес и скопируй приглашение. Отправь его другу.\n"
                      "Друг в вашей Wi-Fi сети подключится по локальному IP. Через интернет нужен VPN "
                      "(Radmin VPN, ZeroTier) или проброс порта на роутере.", "subtitle")
        help1.setWordWrap(True)
        cl.addWidget(help1)
        self.lan_status = label("Мир ещё не открыт для сети.", "chip")
        cl.addWidget(self.lan_status, 0, Qt.AlignmentFlag.AlignLeft)
        row = QHBoxLayout()
        self.lan_port_input = QLineEdit()
        self.lan_port_input.setPlaceholderText("Порт (определится сам)")
        self.lan_port_input.setMaximumWidth(210)
        row.addWidget(self.lan_port_input)
        self.ip_choice = QComboBox()
        self.ip_choice.setMinimumWidth(240)
        row.addWidget(self.ip_choice, 1)
        cl.addLayout(row)
        row = QHBoxLayout()
        b = btn("Узнать мой IP", "tonal")
        b.clicked.connect(self.find_ips)
        row.addWidget(b)
        b = btn("Скопировать приглашение")
        b.clicked.connect(self.make_invite)
        row.addWidget(b)
        row.addStretch()
        cl.addLayout(row)
        lay.addWidget(card)

        card2, c2 = make_card()
        c2.addWidget(label("Я подключаюсь к другу", "section"))
        c2.addWidget(label("Вставь код приглашения (NEXUS-...) или адрес вида 192.168.0.5:54321. "
                           "Лаунчер сам создаст сборку нужной версии и запустит игру. Моды у друга "
                           "и у тебя должны совпадать: поделиться сборкой можно кнопкой «Экспорт».", "subtitle"))
        c2.itemAt(1).widget().setWordWrap(True)
        self.join_input = QLineEdit()
        self.join_input.setPlaceholderText("Код приглашения или адрес")
        self.join_input.returnPressed.connect(self.join_from_text)
        c2.addWidget(self.join_input)
        b = btn("Подключиться", "primary", "play")
        b.clicked.connect(self.join_from_text)
        c2.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(card2)
        lay.addStretch()
        return scrollable(page)

    def build_console_page(self):
        page = QWidget()
        lay = page_layout(page)
        lay.addWidget(label("Консоль", "title"))
        lay.addWidget(label("Вывод игры в реальном времени. Если игра вылетела, причина будет здесь.", "subtitle"))
        self.console = QPlainTextEdit()
        self.console.setObjectName("console")
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(5000)
        lay.addWidget(self.console, 1)
        row = QHBoxLayout()
        b = btn("Очистить", "tonal")
        b.clicked.connect(self.console.clear)
        row.addWidget(b)
        b = btn("Копировать всё", "tonal")
        b.clicked.connect(lambda: QApplication.clipboard().setText(self.console.toPlainText()))
        row.addWidget(b)
        b = btn("Открыть папку логов", "tonal")
        b.clicked.connect(self.open_logs_folder)
        row.addWidget(b)
        b = btn("Проверить и починить")
        b.clicked.connect(lambda: self.repair_instance(self.current_instance()))
        row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        return page

    def build_achievements_page(self):
        page = QWidget()
        lay = page_layout(page)
        lay.addWidget(label("Достижения", "title"))
        self.ach_sub = label("", "subtitle")
        lay.addWidget(self.ach_sub)
        host = QWidget()
        self.ach_layout = QVBoxLayout(host)
        self.ach_layout.setContentsMargins(0, 0, 0, 0)
        self.ach_layout.setSpacing(10)
        lay.addWidget(host)
        lay.addStretch()
        return scrollable(page)

    def build_settings_page(self):
        page = QWidget()
        lay = page_layout(page)
        lay.addWidget(label("Настройки", "title"))

        card, cl = make_card()
        cl.addWidget(label("Игра", "section"))
        cl.addWidget(label("Оперативная память (ГБ)", "subtitle"))
        self.ram_spin = QSpinBox()
        self.ram_spin.setRange(1, 32)
        self.ram_spin.setValue(self.cfg["ram_gb"])
        self.ram_spin.valueChanged.connect(self.save_ram)
        cl.addWidget(self.ram_spin)
        cl.addWidget(label("Дополнительные JVM-аргументы", "subtitle"))
        self.jvm_input = QLineEdit(self.cfg["jvm_args"])
        self.jvm_input.setPlaceholderText("Например: -XX:+UseG1GC (можно оставить пустым)")
        self.jvm_input.editingFinished.connect(self.save_jvm)
        cl.addWidget(self.jvm_input)
        cl.addWidget(label("Путь к Java (пусто — лаунчер сам подберёт и скачает нужную)", "subtitle"))
        jrow = QHBoxLayout()
        self.java_input = QLineEdit(self.cfg["java_path"])
        self.java_input.setPlaceholderText("Например: C:\\Program Files\\Eclipse Adoptium\\jdk-21\\bin\\java.exe")
        self.java_input.editingFinished.connect(self.save_java)
        jrow.addWidget(self.java_input)
        b = btn("Обзор", "tonal")
        b.clicked.connect(self.browse_java)
        jrow.addWidget(b)
        cl.addLayout(jrow)
        cl.addWidget(label("Размер окна игры (0 — по умолчанию)", "subtitle"))
        rrow = QHBoxLayout()
        self.res_w = QSpinBox()
        self.res_w.setRange(0, 10000)
        self.res_w.setValue(self.cfg["res_w"])
        self.res_w.valueChanged.connect(self.save_res)
        rrow.addWidget(self.res_w)
        rrow.addWidget(QLabel("×"))
        self.res_h = QSpinBox()
        self.res_h.setRange(0, 10000)
        self.res_h.setValue(self.cfg["res_h"])
        self.res_h.valueChanged.connect(self.save_res)
        rrow.addWidget(self.res_h)
        cl.addLayout(rrow)
        self.hide_check = QCheckBox("Сворачивать лаунчер на время игры")
        self.hide_check.setChecked(self.cfg["hide_launcher"])
        self.hide_check.toggled.connect(self.save_hide)
        cl.addWidget(self.hide_check)
        lay.addWidget(card)

        card2, c2 = make_card()
        c2.addWidget(label("Оформление", "section"))
        c2.addWidget(label("Вся палитра строится из выбранного цвета, как в Material You.", "subtitle"))
        self.theme_box = QComboBox()
        self.theme_box.addItems(["Тёмная тема", "Светлая тема"])
        self.theme_box.setCurrentIndex(0 if self.cfg["theme"] == "dark" else 1)
        self.theme_box.currentIndexChanged.connect(self.change_theme)
        c2.addWidget(self.theme_box)
        self.land_check = QCheckBox("Показывать пейзаж на заднем фоне")
        self.land_check.setChecked(self.cfg["show_landscape"])
        self.land_check.toggled.connect(self.save_landscape)
        c2.addWidget(self.land_check)
        swatches = QHBoxLayout()
        for color in COLOR_PRESETS:
            b = QPushButton()
            b.setFixedSize(36, 36)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(f"QPushButton {{ background: {color}; border-radius: 18px; padding: 0; border: 2px solid transparent; }}"
                            f"QPushButton:hover {{ border: 2px solid white; }}")
            b.clicked.connect(lambda _=False, c=color: self.set_color(c))
            swatches.addWidget(b)
        b = btn("Свой цвет...", "tonal")
        b.clicked.connect(self.pick_color)
        swatches.addWidget(b)
        swatches.addStretch()
        c2.addLayout(swatches)
        lay.addWidget(card2)

        card3, c3 = make_card()
        c3.addWidget(label("О программе", "section"))
        l1 = label(f"NexusLauncher v{APP_VERSION}. Данные лежат в: {MINECRAFT_DIR}", "subtitle")
        l1.setWordWrap(True)
        c3.addWidget(l1)
        l2 = label("Не является официальным продуктом Minecraft. Не одобрено и не связано с Mojang или Microsoft.", "subtitle")
        l2.setWordWrap(True)
        c3.addWidget(l2)
        row = QHBoxLayout()
        b = btn("Папка лаунчера", "tonal")
        b.clicked.connect(lambda: open_folder(MINECRAFT_DIR))
        row.addWidget(b)
        b = btn("Telegram", "tonal", "telegram")
        b.clicked.connect(lambda: open_url(TELEGRAM_URL))
        row.addWidget(b)
        b = btn("GitHub", "tonal", "github")
        b.clicked.connect(lambda: open_url(GITHUB_URL))
        row.addWidget(b)
        row.addStretch()
        c3.addLayout(row)
        lay.addWidget(card3)
        lay.addStretch()
        return scrollable(page)

    # ---------- тема и настройки ----------

    def apply_theme(self):
        dark = self.cfg["theme"] == "dark"
        PALETTE.clear()
        PALETTE.update(make_palette(self.cfg["seed_color"], dark))
        self.setStyleSheet(build_style(self.cfg["seed_color"], dark))
        self.scene.configure(self.cfg["seed_color"], dark, self.cfg["show_landscape"])
        self.hero2.setText(f'в <span style="color:{PALETTE["primary"]};">Nexus Launcher!</span>')
        for b in self.findChildren(AnimButton):
            b.update()

    def set_color(self, color):
        self.cfg["seed_color"] = color
        save_config(self.cfg)
        self.apply_theme()

    def pick_color(self):
        color = QColorDialog.getColor(QColor(self.cfg["seed_color"]), self, "Цвет оформления")
        if color.isValid():
            self.set_color(color.name())

    def change_theme(self, idx):
        self.cfg["theme"] = "dark" if idx == 0 else "light"
        save_config(self.cfg)
        self.apply_theme()

    def save_landscape(self, checked):
        self.cfg["show_landscape"] = checked
        save_config(self.cfg)
        self.apply_theme()

    def save_ram(self, value):
        self.cfg["ram_gb"] = value
        save_config(self.cfg)

    def save_jvm(self):
        self.cfg["jvm_args"] = self.jvm_input.text().strip()
        save_config(self.cfg)

    def save_java(self):
        self.cfg["java_path"] = self.java_input.text().strip().strip('"')
        save_config(self.cfg)

    def browse_java(self):
        path, _ = QFileDialog.getOpenFileName(self, "Выбери java.exe", "", "Java (java.exe java);;Все файлы (*)")
        if path:
            self.java_input.setText(path)
            self.save_java()

    def save_res(self):
        self.cfg["res_w"] = self.res_w.value()
        self.cfg["res_h"] = self.res_h.value()
        save_config(self.cfg)

    def save_hide(self, checked):
        self.cfg["hide_launcher"] = checked
        save_config(self.cfg)

    # ---------- версии (всегда свежий список с серверов Mojang) ----------

    def fetch_versions(self):
        t = VersionsThread()
        t.done.connect(self.on_versions)
        self.run_thread(t)

    def on_versions(self, versions, latest):
        if versions:
            self.all_versions = versions
            self.populate_versions()
        if latest:
            if self.latest_release and latest != self.latest_release:
                self.say(f"★ Вышла новая версия Minecraft {latest}")
            self.latest_release = latest
            self.latest_label.setText(latest)

    def populate_versions(self):
        kind = self.filter_box.currentText()
        types = {"Релизы": {"release"}, "Снапшоты": {"snapshot"},
                 "Старые (beta/alpha)": {"old_beta", "old_alpha"}, "Все": None}[kind]
        self.new_version.clear()
        if self.all_versions:
            ids = [i for i, t in self.all_versions if types is None or t in types]
        else:
            ids = ["1.21.1", "1.20.1", "1.19.4", "1.18.2", "1.16.5", "1.12.2", "1.8.9", "1.7.10"]
        self.new_version.addItems(ids)

    def new_instance_from_latest(self):
        self.nav.setCurrentRow(ROW_INSTANCES)
        self.filter_box.setCurrentIndex(0)
        idx = self.new_version.findText(self.latest_release)
        if idx >= 0:
            self.new_version.setCurrentIndex(idx)
        self.new_name.setFocus()

    # ---------- сборки ----------

    def refresh_instances(self):
        self.instance_box.blockSignals(True)
        self.instance_box.clear()
        for inst in self.cfg["instances"]:
            self.instance_box.addItem(inst["name"])
        idx = self.instance_box.findText(self.cfg["selected"])
        self.instance_box.setCurrentIndex(max(idx, 0))
        self.instance_box.blockSignals(False)
        cur = self.current_instance()
        if cur:
            self.cfg["selected"] = cur["name"]
        self.update_instance_info()

        self.inst_list.clear()
        for inst in self.cfg["instances"]:
            played = inst.get("playtime", 0)
            extra = f" · {fmt_time(played)}" if played else ""
            item = QListWidgetItem(QIcon(instance_pixmap(inst, 40)),
                                   f"{inst['name']}\n{inst['version']} · {inst['loader']}{extra}")
            self.inst_list.addItem(item)

        clear_layout(self.cards_layout)
        for inst in self.cfg["instances"]:
            self.cards_layout.addWidget(self.make_instance_card(inst))
        add = ClickFrame()
        add.setObjectName("icard")
        add.setFixedSize(190, 98)
        add.setCursor(Qt.CursorShape.PointingHandCursor)
        al = QVBoxLayout(add)
        al.setAlignment(Qt.AlignmentFlag.AlignCenter)
        plus = btn("", "tonal", "plus")
        plus.setFixedSize(36, 36)
        plus.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        al.addWidget(plus, 0, Qt.AlignmentFlag.AlignCenter)
        al.addWidget(label("Создать сборку", "subtitle"), 0, Qt.AlignmentFlag.AlignCenter)
        add.clicked.connect(lambda: self.nav.setCurrentRow(ROW_INSTANCES))
        self.cards_layout.addWidget(add)
        self.cards_layout.addStretch()
        self.update_progress_card()

    def make_instance_card(self, inst):
        card = ClickFrame()
        card.setObjectName("icard")
        card.setFixedSize(290, 98)
        card.setProperty("selected", inst["name"] == self.cfg["selected"])
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(card)
        lay.setContentsMargins(12, 8, 10, 8)
        lay.setSpacing(10)
        ic = QLabel()
        ic.setPixmap(instance_pixmap(inst, 56))
        ic.setFixedSize(56, 56)
        lay.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(0)
        name = QLabel(QFontMetrics(card.font()).elidedText(inst["name"], Qt.TextElideMode.ElideRight, 105))
        name.setObjectName("section")
        col.addWidget(name)
        col.addWidget(label(f"{inst['version']} · {inst['loader']}", "subtitle"))
        lay.addLayout(col, 1)
        play = btn("", "primary", "play")
        play.setFixedSize(40, 40)
        play.setToolTip("Играть")
        play.clicked.connect(lambda _=False, i=inst: self.play_instance(i))
        lay.addWidget(play)
        dots = btn("", "ghost", "dots")
        dots.setFixedSize(30, 40)
        dots.clicked.connect(lambda _=False, i=inst, w=dots: self.show_instance_menu(i, w))
        lay.addWidget(dots)
        card.clicked.connect(lambda i=inst: self.select_instance(i["name"]))
        return card

    def show_instance_menu(self, inst, anchor):
        m = QMenu(self)
        for text, fn in [
            ("Играть", self.play_instance), ("Открыть папку", self.open_instance_folder),
            ("Проверить и починить", self.repair_instance), ("Дублировать", self.clone_instance),
            ("Бэкап миров", self.backup_worlds), ("Экспорт в ZIP", self.export_instance),
            ("Удалить", self.delete_instance),
        ]:
            act = m.addAction(text)
            act.triggered.connect(lambda _=False, f=fn: f(inst))
        m.exec(anchor.mapToGlobal(QPoint(0, anchor.height())))

    def select_instance(self, name):
        self.cfg["selected"] = name
        save_config(self.cfg)
        self.refresh_instances()

    def update_instance_info(self):
        inst = self.current_instance()
        if not inst:
            self.instance_info.setText("Нет сборок. Создай её на вкладке «Сборки».")
            return
        text = f"Minecraft {inst['version']} · {inst['loader']}"
        if inst.get("playtime"):
            text += f"  ·  Время в игре: {fmt_time(inst['playtime'])}"
        if inst.get("last_played"):
            text += f"  ·  Последний запуск: {inst['last_played']}"
        self.instance_info.setText(text)

    def update_progress_card(self):
        self.progress_total.setText(fmt_time(total_playtime(self.cfg)) if total_playtime(self.cfg) else "0 мин")
        got = len(self.cfg["unlocked"])
        self.progress_sub.setText(f"Сборок: {len(self.cfg['instances'])} · Достижений: {got}/{len(ACHIEVEMENTS)}")

    def on_instance_changed(self, idx):
        if idx < 0:
            return
        self.cfg["selected"] = self.instance_box.currentText()
        save_config(self.cfg)
        self.refresh_instances()

    def create_instance(self):
        name = self.new_name.text().strip()
        version = self.new_version.currentText()
        loader = self.new_loader.currentText()
        if not name:
            self.list_status.setText("Введи название сборки")
            return
        if any(i["name"] == name for i in self.cfg["instances"]):
            self.list_status.setText("Сборка с таким названием уже есть")
            return
        if not version:
            self.list_status.setText("Выбери версию игры")
            return
        self.cfg["instances"].append({"name": name, "version": version, "loader": loader})
        self.cfg["selected"] = name
        save_config(self.cfg)
        self.new_name.clear()
        self.refresh_instances()
        note = "Игра и загрузчик скачаются при первом запуске."
        if loader == "OptiFine":
            note = "Сначала установи OptiFine кнопкой ниже (нужен скачанный .jar)."
        self.list_status.setText(f"Сборка «{name}» создана. {note}")
        self.check_achievements()

    def selected_list_instance(self):
        row = self.inst_list.currentRow()
        if row < 0:
            self.list_status.setText("Сначала выбери сборку в списке")
            return None
        return self.cfg["instances"][row]

    def with_selected(self, fn):
        inst = self.selected_list_instance()
        if inst:
            fn(inst)

    def open_instance_folder(self, inst):
        if inst:
            open_folder(instance_dir(inst))

    def clone_instance(self, inst):
        existing = {i["name"] for i in self.cfg["instances"]}
        base = f"{inst['name']} (копия)"
        name, n = base, 2
        while name in existing:
            name = f"{base} {n}"
            n += 1
        src, dst = instance_dir(inst), instance_dir({"name": name})
        new_inst = {k: v for k, v in inst.items() if k not in ("playtime", "last_played")}
        new_inst["name"] = name

        def job():
            if os.path.isdir(src):
                shutil.copytree(src, dst)
            else:
                os.makedirs(dst, exist_ok=True)
            return name

        self.list_status.setText("Копирую сборку...")
        t = FuncThread(job)
        t.done.connect(lambda _: self.on_clone_done(new_inst))
        t.error.connect(self.list_status.setText)
        self.run_thread(t)

    def on_clone_done(self, new_inst):
        self.cfg["instances"].append(new_inst)
        save_config(self.cfg)
        self.refresh_instances()
        self.list_status.setText(f"Создана копия «{new_inst['name']}»")
        self.say(f"Создана копия «{new_inst['name']}»")
        self.check_achievements()

    def backup_worlds(self, inst):
        saves = os.path.join(instance_dir(inst), "saves")
        if not os.path.isdir(saves) or not os.listdir(saves):
            self.say("В этой сборке пока нет миров")
            return
        os.makedirs(BACKUPS_DIR, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base = os.path.join(BACKUPS_DIR, f"{safe_name(inst['name'])}_{stamp}")
        self.say("Создаю копию миров...")
        t = FuncThread(lambda: shutil.make_archive(base, "zip", saves))
        t.done.connect(lambda p: self.say(f"Копия миров сохранена: {os.path.basename(p)}"))
        t.error.connect(self.say)
        self.run_thread(t)

    def export_instance(self, inst):
        src = instance_dir(inst)
        if not os.path.isdir(src):
            self.say("Папка сборки ещё не создана: сначала запусти её")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт сборки", f"{safe_name(inst['name'])}.zip", "ZIP (*.zip)")
        if not path:
            return
        base = path[:-4] if path.lower().endswith(".zip") else path
        self.say("Упаковываю сборку...")
        t = FuncThread(lambda: shutil.make_archive(base, "zip", src))
        t.done.connect(lambda p: self.say(f"Сборка экспортирована: {os.path.basename(p)}"))
        t.error.connect(self.say)
        self.run_thread(t)

    def delete_instance(self, inst):
        if len(self.cfg["instances"]) == 1:
            self.say("Нельзя удалить последнюю сборку")
            return
        answer = QMessageBox.question(
            self, "Удаление сборки",
            f"Удалить сборку «{inst['name']}» вместе с файлами (миры, моды)?\n"
            "Нет — убрать из списка, но оставить файлы.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Cancel:
            return
        if answer == QMessageBox.StandardButton.Yes:
            shutil.rmtree(instance_dir(inst), ignore_errors=True)
        self.cfg["instances"].remove(inst)
        if self.cfg["selected"] == inst["name"]:
            self.cfg["selected"] = self.cfg["instances"][0]["name"]
        save_config(self.cfg)
        self.refresh_instances()
        self.say("Сборка удалена")

    def repair_instance(self, inst):
        if not inst or self.game_running:
            self.say("Дождись окончания текущей работы")
            return
        self.console.appendPlainText(f"--- Проверка сборки «{inst['name']}» ---")
        t = RepairThread(dict(inst), copy.deepcopy(self.cfg))
        t.status.connect(self.status_label.setText)
        t.progress.connect(self.bar.setValue)
        t.maximum.connect(self.bar.setMaximum)
        t.log.connect(self.console.appendPlainText)
        t.done.connect(lambda text: (self.status_label.setText(text), self.say(text)))
        self.say("Проверяю файлы сборки...")
        self.run_thread(t)

    # ---------- каталог сборок и импорт ----------

    def start_mrpack(self, project_id=None, title="", path=None, icon_url=None, status_label=None):
        if self.pack_busy:
            return
        self.pack_busy = True
        status_label = status_label or self.pack_status
        names = [i["name"] for i in self.cfg["instances"]]
        t = MrpackThread(names, project_id=project_id, title=title, path=path, icon_url=icon_url)
        t.status.connect(status_label.setText)
        t.progress.connect(self.pack_bar.setValue)
        t.maximum.connect(self.pack_bar.setMaximum)
        t.done.connect(self.on_pack_done)
        t.error.connect(lambda msg: (status_label.setText(msg), self.pack_unlock()))
        self.run_thread(t)

    def pack_unlock(self):
        self.pack_busy = False

    def on_pack_done(self, inst):
        self.pack_unlock()
        self.cfg["instances"].append(inst)
        self.cfg["selected"] = inst["name"]
        save_config(self.cfg)
        self.refresh_instances()
        self.pack_status.setText(f"Сборка «{inst['name']}» установлена. Запускай её на вкладке «Главная».")
        self.list_status.setText(f"Сборка «{inst['name']}» установлена.")
        self.say(f"Сборка «{inst['name']}» установлена")
        self.check_achievements()

    def import_mrpack(self):
        path, _ = QFileDialog.getOpenFileName(self, "Выбери файл сборки", "", "Modrinth pack (*.mrpack)")
        if path:
            self.list_status.setText("Устанавливаю сборку...")
            self.start_mrpack(path=path, status_label=self.list_status)

    def fill_hits(self, widget, hits):
        gen = (widget.property("gen") or 0) + 1
        widget.setProperty("gen", gen)
        widget.clear()
        placeholder = QIcon(cube_pixmap(*LOADER_COLORS["Сборка"], size=44))
        for h in hits:
            item = QListWidgetItem(placeholder, f"{h['title']}\n{h['description'][:90]}")
            widget.addItem(item)
        urls = [(i, h["icon_url"]) for i, h in enumerate(hits) if h.get("icon_url")]
        if urls:
            t = IconLoaderThread(gen, urls)
            t.loaded.connect(lambda g, row, data, w=widget: self.on_icon(w, g, row, data))
            self.run_thread(t)

    def on_icon(self, widget, gen, row, data):
        if widget.property("gen") != gen or row >= widget.count():
            return
        pm = QPixmap()
        if pm.loadFromData(data) and not pm.isNull():
            widget.item(row).setIcon(QIcon(pm))

    def search_packs(self):
        self.pack_status.setText("Ищу сборки...")
        t = SearchThread(self.pack_search.text(), "modpack")
        t.done.connect(self.show_packs)
        t.error.connect(self.pack_status.setText)
        self.run_thread(t)

    def show_packs(self, hits):
        self.pack_hits = hits
        self.fill_hits(self.pack_list, hits)
        self.pack_status.setText(f"Найдено сборок: {len(hits)}")

    def install_pack(self):
        row = self.pack_list.currentRow()
        if row < 0:
            self.pack_status.setText("Сначала выбери сборку в списке")
            return
        hit = self.pack_hits[row]
        self.start_mrpack(project_id=hit["project_id"], title=hit["title"], icon_url=hit.get("icon_url"))

    # ---------- OptiFine ----------

    def install_optifine(self):
        path, _ = QFileDialog.getOpenFileName(self, "Выбери скачанный OptiFine", "", "Java (*.jar)")
        if not path:
            return
        m = re.search(r"OptiFine_([0-9.]+)_", os.path.basename(path))
        if not m:
            self.list_status.setText("Не удалось определить версию Minecraft по имени файла OptiFine")
            return
        self.list_status.setText(f"Готовлю Minecraft {m.group(1)}...")
        t = OptiFinePrepThread(m.group(1))
        t.done.connect(lambda v: self.start_optifine_installer(path, v))
        t.error.connect(self.list_status.setText)
        self.run_thread(t)

    def start_optifine_installer(self, jar_path, mc_version):
        try:
            subprocess.Popen(["java", "-jar", jar_path])
        except Exception as e:
            self.list_status.setText(f"Не удалось запустить установщик: {e}")
            return
        self.list_status.setText(
            "Открылся установщик OptiFine. Если в нём есть поле Folder, впиши туда "
            f"{MINECRAFT_DIR} и нажми Install. Потом создай сборку: версия {mc_version}, загрузчик OptiFine.")

    # ---------- аккаунты и скин ----------

    def refresh_accounts(self):
        self.acc_list.clear()
        for a in self.cfg["accounts"]:
            kind = "Ely.by" if a["type"] == "ely" else "по нику"
            mark = "✓ " if a["id"] == self.cfg["active_account"] else ""
            item = QListWidgetItem(f"{mark}{a['name']} — {kind}")
            item.setData(Qt.ItemDataRole.UserRole, a["id"])
            self.acc_list.addItem(item)
        self.account_box.blockSignals(True)
        self.account_box.clear()
        for a in self.cfg["accounts"]:
            self.account_box.addItem(f"{a['name']} ({'Ely.by' if a['type'] == 'ely' else 'ник'})", a["id"])
        self.account_box.setCurrentIndex(max(self.account_box.findData(self.cfg["active_account"]), 0))
        self.account_box.blockSignals(False)
        self.load_skin()

    def load_skin(self):
        a = self.active_account()
        self.skin_name.setText(f'{html.escape(a["name"])} <span style="color:#4caf50;">●</span>')
        if a["type"] == "ely":
            self.skin_hint.setText("Скин Ely.by. Потяни, чтобы повернуть")
            t = SkinThread(a["name"])
            t.done.connect(lambda data, aid=a["id"]: self.on_skin(aid, data))
            self.run_thread(t)
        else:
            self.skin_view.set_skin(None)
            self.skin_hint.setText("Скин по умолчанию. Войди через Ely.by, чтобы увидеть свой.")

    def on_skin(self, aid, data):
        if aid != self.cfg["active_account"]:
            return
        img = QImage()
        if data and img.loadFromData(data):
            self.skin_view.set_skin(img)
        else:
            self.skin_view.set_skin(None)
            self.skin_hint.setText("У этого аккаунта нет скина на Ely.by, показан скин по умолчанию.")

    def on_account_box(self, idx):
        aid = self.account_box.itemData(idx)
        if aid and aid != self.cfg["active_account"]:
            self.activate_account(aid)

    def activate_account(self, aid):
        self.cfg["active_account"] = aid
        save_config(self.cfg)
        self.refresh_accounts()
        self.say(f"Аккаунт: {self.active_account()['name']}")

    def set_active_selected(self):
        item = self.acc_list.currentItem()
        if not item:
            self.ely_status.setText("Выбери аккаунт в списке")
            return
        self.activate_account(item.data(Qt.ItemDataRole.UserRole))

    def delete_account(self):
        item = self.acc_list.currentItem()
        if not item:
            self.ely_status.setText("Выбери аккаунт в списке")
            return
        if len(self.cfg["accounts"]) == 1:
            self.say("Нельзя удалить единственный аккаунт")
            return
        aid = item.data(Qt.ItemDataRole.UserRole)
        self.cfg["accounts"] = [a for a in self.cfg["accounts"] if a["id"] != aid]
        if self.cfg["active_account"] == aid:
            self.cfg["active_account"] = self.cfg["accounts"][0]["id"]
        save_config(self.cfg)
        self.refresh_accounts()

    def add_offline(self):
        nick = self.nick_input.text().strip()
        if not (3 <= len(nick) <= 16) or not nick.replace("_", "").isalnum():
            self.say("Ник: 3–16 символов, латиница, цифры и _")
            return
        for a in self.cfg["accounts"]:
            if a["type"] == "offline" and a["name"] == nick:
                self.activate_account(a["id"])
                return
        acc = {"id": uuid.uuid4().hex, "type": "offline", "name": nick}
        self.cfg["accounts"].append(acc)
        self.nick_input.clear()
        self.activate_account(acc["id"])
        self.check_achievements()

    def login_ely(self):
        user = self.ely_login.text().strip()
        pwd = self.ely_pass.text()
        if not user or not pwd:
            self.ely_status.setText("Введи логин и пароль")
            return
        self.ely_btn.setEnabled(False)
        self.ely_status.setText("Вхожу...")
        t = ElyLoginThread(user, pwd)
        t.done.connect(self.on_ely_ok)
        t.error.connect(self.on_ely_error)
        self.run_thread(t)

    def on_ely_ok(self, data):
        self.ely_btn.setEnabled(True)
        self.ely_pass.clear()
        self.ely_login.clear()
        existing = next((a for a in self.cfg["accounts"] if a["type"] == "ely" and a.get("uuid") == data["uuid"]), None)
        if existing:
            existing.update(data)
            aid = existing["id"]
        else:
            aid = uuid.uuid4().hex
            self.cfg["accounts"].append({"id": aid, "type": "ely", **data})
        self.ely_status.setText(f"Вход выполнен: {data['name']}")
        self.activate_account(aid)
        self.check_achievements()

    def on_ely_error(self, msg):
        self.ely_btn.setEnabled(True)
        self.ely_status.setText(msg)

    def on_account_updated(self, aid, fields):
        for a in self.cfg["accounts"]:
            if a["id"] == aid:
                a.update(fields)
        save_config(self.cfg)

    # ---------- запуск игры ----------

    def play_instance(self, inst, join=None):
        if not inst:
            self.status_label.setText("Сначала создай сборку на вкладке «Сборки»")
            return
        if self.game_running:
            self.say("Игра уже запущена")
            return
        self.select_instance(inst["name"])
        self.nav.setCurrentRow(ROW_HOME)
        self.game_running = True
        self._auto_repair_done = False
        self.lan_port = 0
        self.play_btn.setEnabled(False)
        self.console.clear()
        t = LaunchThread(dict(inst), copy.deepcopy(self.cfg), copy.deepcopy(self.active_account()), join)
        t.status.connect(self.status_label.setText)
        t.progress.connect(self.bar.setValue)
        t.maximum.connect(self.bar.setMaximum)
        t.log.connect(self.on_game_log)
        t.account_updated.connect(self.on_account_updated)
        t.game_started.connect(self.on_game_started)
        t.game_finished.connect(self.on_game_finished)
        t.finished.connect(self.on_launch_thread_finished)
        self.run_thread(t)

    def on_launch_thread_finished(self):
        self.game_running = False
        self.play_btn.setEnabled(True)
        if self._closing:
            QApplication.quit()

    def on_game_log(self, line):
        self.console.appendPlainText(line)
        m = LAN_RE.search(line)
        if m:
            self.lan_port = int(m.group(1))
            self.lan_port_input.setText(str(self.lan_port))
            self.lan_status.setText(f"Мир открыт для сети, порт {self.lan_port}")
            self.say(f"Мир открыт для сети, порт {self.lan_port}")

    def on_game_started(self):
        self.cfg["stats"]["launches"] += 1
        save_config(self.cfg)
        self.check_achievements()
        if self.cfg["hide_launcher"]:
            self.showMinimized()

    def on_game_finished(self, name, code, seconds):
        for inst in self.cfg["instances"]:
            if inst["name"] == name:
                inst["playtime"] = inst.get("playtime", 0) + seconds
                inst["last_played"] = datetime.now().strftime("%d.%m.%Y %H:%M")
        save_config(self.cfg)
        self.refresh_instances()
        self.check_achievements()
        self.lan_status.setText("Мир ещё не открыт для сети.")
        if self._closing:
            return
        if self.isMinimized():
            self.showNormal()
        self.activateWindow()
        if code == 0:
            self.status_label.setText(f"Игра закрыта. Сессия: {fmt_time(seconds)}")
            return
        self.status_label.setText(f"Игра завершилась с ошибкой (код {code}). Подробности во вкладке «Консоль».")
        if not self._auto_repair_done and LIB_ERROR_RE.search(self.console.toPlainText()):
            self._auto_repair_done = True
            self.say("Не хватает или повреждены файлы. Запускаю автопочинку...")
            inst = next((i for i in self.cfg["instances"] if i["name"] == name), None)
            if inst:
                self.repair_instance(inst)
                return
        self.nav.setCurrentRow(ROW_CONSOLE)

    def open_logs_folder(self):
        inst = self.current_instance()
        if inst:
            open_folder(os.path.join(instance_dir(inst), "logs"))

    # ---------- мультиплеер ----------

    def find_ips(self):
        self.say("Определяю адреса...")
        t = FuncThread(lookup_ips)
        t.done.connect(self.on_ips)
        t.error.connect(self.say)
        self.run_thread(t)

    def on_ips(self, text):
        data = json.loads(text)
        self.local_ip, self.public_ip = data.get("local", ""), data.get("public", "")
        self.ip_choice.clear()
        if self.local_ip:
            self.ip_choice.addItem(f"{self.local_ip} (локальная сеть)", self.local_ip)
        if self.public_ip:
            self.ip_choice.addItem(f"{self.public_ip} (интернет, нужен проброс порта)", self.public_ip)
        self.say("Адреса определены" if self.ip_choice.count() else "Не удалось определить адрес")

    def make_invite(self):
        inst = self.current_instance()
        ip = self.ip_choice.currentData()
        port = self.lan_port_input.text().strip()
        if not ip:
            self.say("Сначала нажми «Узнать мой IP»")
            return
        if not port.isdigit():
            self.say("Укажи порт: открой мир для сети в игре")
            return
        payload = {"v": inst["version"], "l": invite_loader(inst), "a": f"{ip}:{port}"}
        code = "NEXUS-" + base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
        QApplication.clipboard().setText(code)
        self.say("Приглашение скопировано. Отправь его другу")

    def join_from_text(self):
        text = self.join_input.text().strip()
        if not text:
            self.say("Вставь код приглашения или адрес")
            return
        version = loader = None
        addr = text
        if text.upper().startswith("NEXUS-"):
            try:
                raw = text[6:]
                raw += "=" * (-len(raw) % 4)
                data = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
                version, loader, addr = data["v"], data["l"], data["a"]
            except Exception:
                self.say("Не удалось прочитать код приглашения")
                return
        host, _, port = addr.rpartition(":") if ":" in addr else (addr, "", "25565")
        if not port.isdigit() or not host:
            self.say("Адрес должен быть вида 192.168.0.5:54321")
            return

        if version:
            inst = next((i for i in self.cfg["instances"]
                         if i["version"] == version and i["loader"] == loader), None)
            if not inst:
                existing = {i["name"] for i in self.cfg["instances"]}
                base = f"Мир друга {version}"
                name, n = base, 2
                while name in existing:
                    name = f"{base} ({n})"
                    n += 1
                inst = {"name": name, "version": version, "loader": loader}
                self.cfg["instances"].append(inst)
                save_config(self.cfg)
                self.refresh_instances()
                self.check_achievements()
        else:
            inst = self.current_instance()
        QApplication.clipboard().setText(f"{host}:{port}")
        self.say(f"Адрес {host}:{port} скопирован. Если игра не подключилась сама, добавь его в список серверов")
        self.play_instance(inst, join=(host, int(port)))

    # ---------- моды, ресурспаки, шейдеры ----------

    def current_kind(self):
        return KINDS[self.kind_box.currentText()]

    def content_dir(self, inst):
        return os.path.join(instance_dir(inst), self.current_kind()[1])

    def on_kind_changed(self, _):
        self.hits = []
        self.mod_list.clear()
        self.mods_status.setText("")
        self.refresh_mods_page()

    def refresh_mods_page(self):
        inst = self.current_instance()
        kind = self.kind_box.currentText()
        self.mods_title.setText(kind)
        if not inst:
            self.mods_header.setText("Нет сборок")
            return
        ptype, _ = self.current_kind()
        loader = mod_loader_of(inst)
        base = f"Сборка «{inst['name']}» · Minecraft {inst['version']}"
        if ptype == "mod":
            if loader:
                text = f"{base} · загрузчик {loader}."
            else:
                text = (f"{base}. В сборке с загрузчиком {inst['loader']} моды ставить нельзя, "
                        "создай сборку с Fabric или Forge.")
        elif ptype == "shader":
            text = f"{base}. Шейдеры работают с Iris (на Fabric) или OptiFine."
        else:
            text = base + "."
        self.mods_header.setText(text + " Сборку можно выбрать на главной.")
        self.toggle_btn.setVisible(ptype == "mod")
        self.update_btn.setVisible(ptype == "mod")
        self.refresh_installed_mods()

    def refresh_installed_mods(self):
        self.installed_list.clear()
        inst = self.current_instance()
        if not inst:
            return
        d = self.content_dir(inst)
        if not os.path.isdir(d):
            return
        for f in sorted(os.listdir(d)):
            low = f.lower()
            if low.endswith((".jar", ".jar.disabled", ".zip")):
                off = low.endswith(".disabled")
                shown = f[:-len(".disabled")] if off else f
                item = QListWidgetItem(("[выкл]  " if off else "") + shown)
                item.setData(Qt.ItemDataRole.UserRole, f)
                self.installed_list.addItem(item)

    def selected_installed_file(self):
        item = self.installed_list.currentItem()
        inst = self.current_instance()
        if not item or not inst:
            self.mods_status.setText("Выбери файл в списке установленных")
            return None
        return os.path.join(self.content_dir(inst), item.data(Qt.ItemDataRole.UserRole))

    def remove_mod(self):
        path = self.selected_installed_file()
        if not path:
            return
        try:
            os.remove(path)
            self.mods_status.setText(f"Удалено: {os.path.basename(path)}")
        except OSError as e:
            self.mods_status.setText(f"Не удалось удалить: {e}")
        self.refresh_installed_mods()

    def toggle_mod(self):
        path = self.selected_installed_file()
        if not path:
            return
        try:
            if path.lower().endswith(".disabled"):
                os.rename(path, path[:-len(".disabled")])
                self.mods_status.setText("Мод включён")
            elif path.lower().endswith(".jar"):
                os.rename(path, path + ".disabled")
                self.mods_status.setText("Мод выключен (файл остался в папке)")
        except OSError as e:
            self.mods_status.setText(f"Не удалось переименовать: {e}")
        self.refresh_installed_mods()

    def update_mods(self):
        inst = self.current_instance()
        loader = mod_loader_of(inst) if inst else None
        if not loader:
            self.mods_status.setText("В этой сборке нет загрузчика модов")
            return
        folder = self.content_dir(inst)
        if not os.path.isdir(folder):
            self.mods_status.setText("В сборке ещё нет модов")
            return
        t = UpdateModsThread(folder, loader, inst["version"])
        t.status.connect(self.mods_status.setText)
        t.finished.connect(self.refresh_installed_mods)
        self.run_thread(t)

    def open_content_folder(self):
        inst = self.current_instance()
        if inst:
            open_folder(self.content_dir(inst))

    def search_mods(self):
        inst = self.current_instance()
        if not inst:
            return
        ptype, _ = self.current_kind()
        loader = mod_loader_of(inst) if ptype == "mod" else None
        if ptype == "mod" and not loader:
            self.mods_status.setText("В этой сборке нет загрузчика модов (нужен Fabric или Forge)")
            return
        self.mods_status.setText("Ищу...")
        t = SearchThread(self.search_input.text(), ptype, loader, inst["version"] or None)
        t.done.connect(self.show_results)
        t.error.connect(self.mods_status.setText)
        self.run_thread(t)

    def show_results(self, hits):
        self.hits = hits
        self.fill_hits(self.mod_list, hits)
        self.mods_status.setText(f"Найдено: {len(hits)}")

    def install_mod(self):
        row = self.mod_list.currentRow()
        inst = self.current_instance()
        if row < 0 or not inst:
            self.mods_status.setText("Сначала выбери элемент в списке")
            return
        ptype, _ = self.current_kind()
        loader = mod_loader_of(inst) if ptype == "mod" else None
        if ptype == "mod" and not loader:
            self.mods_status.setText("В этой сборке нет загрузчика модов")
            return
        hit = self.hits[row]
        t = InstallModThread(hit["project_id"], hit["title"], inst["version"] or None, loader, self.content_dir(inst))
        t.status.connect(self.mods_status.setText)
        t.finished.connect(lambda t=t, p=ptype: self.on_mod_installed(t, p))
        self.run_thread(t)

    def on_mod_installed(self, t, ptype):
        self.refresh_installed_mods()
        if ptype == "mod" and t.installed:
            self.cfg["stats"]["mods_installed"] += len(t.installed)
            save_config(self.cfg)
            self.check_achievements()

    # ---------- достижения ----------

    def check_achievements(self, silent=False):
        new = []
        for aid, title, _desc, getter, target, _unit in ACHIEVEMENTS:
            if aid not in self.cfg["unlocked"] and getter(self.cfg) >= target:
                self.cfg["unlocked"].append(aid)
                new.append(title)
        if new:
            save_config(self.cfg)
            if not silent:
                self.say("★ Достижение: " + ", ".join(new))
        self.update_progress_card()
        if self.stack.currentIndex() == ROW_TO_PAGE[ROW_ACH]:
            self.refresh_achievements()

    def refresh_achievements(self):
        clear_layout(self.ach_layout)
        self.ach_sub.setText(f"Получено {len(self.cfg['unlocked'])} из {len(ACHIEVEMENTS)}")
        for aid, title, desc, getter, target, unit in ACHIEVEMENTS:
            got = aid in self.cfg["unlocked"]
            cur = min(getter(self.cfg), target)
            card, cl = make_hcard()
            star = label("★" if got else "☆", "bignum")
            star.setStyleSheet(f"color: {PALETTE['primary'] if got else PALETTE['outline']};")
            star.setFixedWidth(34)
            cl.addWidget(star)
            col = QVBoxLayout()
            col.setSpacing(2)
            col.addWidget(label(title, "section"))
            col.addWidget(label(desc, "subtitle"))
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(int(cur * 100 / target))
            bar.setTextVisible(False)
            col.addWidget(bar)
            cl.addLayout(col, 1)
            if unit == "h":
                value = f"{cur / 3600:.1f} / {target // 3600} ч"
            else:
                value = f"{cur} / {target}"
            cl.addWidget(label("Получено" if got else value, "chip"))
            self.ach_layout.addWidget(card)


if __name__ == "__main__":
    if sys.platform.startswith("win"):
        try:  # чтобы в панели задач показывалась иконка лаунчера, а не Python
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NexusLauncher.App")
        except Exception:
            pass
    app = QApplication(sys.argv)
    if os.path.exists(LOGO_PATH):
        app.setWindowIcon(QIcon(LOGO_PATH))
    window = NexusLauncher()
    window.show()
    sys.exit(app.exec())
