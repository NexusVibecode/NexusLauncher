import os
import re
import sys
import copy
import json
import time
import uuid
import shutil
import hashlib
import tempfile
import subprocess
import traceback
from datetime import datetime

import requests
import minecraft_launcher_lib
from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtGui import QColor, QImage, QPixmap, QPainter, QIcon
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QFrame, QStackedWidget,
    QLineEdit, QPushButton, QLabel, QProgressBar, QComboBox, QListWidget,
    QListWidgetItem, QSpinBox, QColorDialog, QFileDialog, QMessageBox,
    QPlainTextEdit, QCheckBox, QScrollArea
)

APP_VERSION = "0.4"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOGO_PATH = os.path.join(BASE_DIR, "logo.svg")

MINECRAFT_DIR = os.path.join(os.path.expanduser("~"), ".nexuslauncher")
INSTANCES_DIR = os.path.join(MINECRAFT_DIR, "instances")
BACKUPS_DIR = os.path.join(MINECRAFT_DIR, "backups")
CONFIG_PATH = os.path.join(MINECRAFT_DIR, "launcher_config.json")
AUTHLIB_PATH = os.path.join(MINECRAFT_DIR, "authlib-injector.jar")
HEADERS = {"User-Agent": f"NexusLauncher/{APP_VERSION} (personal project)"}

ELY_AUTH = "https://authserver.ely.by/auth"
ELY_AUTHLIB_URL = "https://authserver.ely.by/api/authlib-injector"
AUTHLIB_LATEST = "https://authlib-injector.yushi.moe/artifact/latest.json"
MOJANG_MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
MODRINTH = "https://api.modrinth.com/v2"

LOADERS = ["Vanilla", "Fabric", "Forge", "OptiFine"]

# что можно искать на вкладке «Моды»: название -> (тип проекта Modrinth, папка в сборке)
KINDS = {
    "Моды": ("mod", "mods"),
    "Ресурспаки": ("resourcepack", "resourcepacks"),
    "Шейдеры": ("shader", "shaderpacks"),
}

COLOR_PRESETS = ["#6750A4", "#1E88E5", "#00897B", "#43A047", "#F9A825", "#E53935", "#D81B60"]

# номера страниц (порядок такой же, как в боковом меню)
PAGE_PLAY, PAGE_INSTANCES, PAGE_CATALOG, PAGE_MODS, PAGE_CONSOLE, PAGE_ACCOUNT, PAGE_SETTINGS = range(7)

DEFAULT_CONFIG = {
    "account_type": "offline",
    "nickname": "Player",
    "ely": {},
    "seed_color": "#6750A4",
    "theme": "dark",
    "ram_gb": 2,
    "jvm_args": "",
    "java_path": "",
    "res_w": 0,
    "res_h": 0,
    "hide_launcher": True,
    "instances": [],
    "selected": "",
}


# ---------- Конфиг и сборки ----------

def load_config():
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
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
    with open(path, "wb") as out:
        out.write(r.content)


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


# ---------- Скин ----------

def steve_image():
    """Рисует упрощённого Стива 16x32 пикселей."""
    img = QImage(16, 32, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)

    def rect(x, y, w, h, color):
        p.fillRect(x, y, w, h, QColor(color))

    skin, hair, shirt, pants = "#c49a76", "#4b3621", "#00a9a9", "#3a3a9c"
    rect(4, 0, 8, 8, skin)
    rect(4, 0, 8, 2, hair)
    rect(4, 2, 1, 1, hair)
    rect(11, 2, 1, 1, hair)
    rect(5, 4, 2, 1, "#ffffff")
    rect(9, 4, 2, 1, "#ffffff")
    rect(6, 4, 1, 1, "#3d3a8f")
    rect(9, 4, 1, 1, "#3d3a8f")
    rect(7, 5, 2, 1, "#8d6240")
    rect(6, 6, 4, 1, "#7a4e32")
    rect(4, 8, 8, 12, shirt)
    rect(0, 8, 4, 12, skin)
    rect(12, 8, 4, 12, skin)
    rect(0, 8, 4, 4, shirt)
    rect(12, 8, 4, 4, shirt)
    rect(4, 20, 4, 12, pants)
    rect(8, 20, 4, 12, pants)
    rect(4, 30, 4, 2, "#6b6b6b")
    rect(8, 30, 4, 2, "#6b6b6b")
    p.end()
    return img


def build_figure(skin):
    """Собирает вид спереди (16x32) из текстуры скина. skin=None даёт Стива."""
    if skin is None or skin.isNull():
        return steve_image()
    skin = skin.convertToFormat(QImage.Format.Format_ARGB32)
    if skin.width() != 64:
        skin = skin.scaledToWidth(64, Qt.TransformationMode.FastTransformation)
    h = skin.height()

    fig = QImage(16, 32, QImage.Format.Format_ARGB32)
    fig.fill(Qt.GlobalColor.transparent)
    p = QPainter(fig)

    def part(sx, sy, w, hh, dx, dy, mirror=False):
        img = skin.copy(sx, sy, w, hh)
        if mirror:
            img = img.mirrored(True, False)
        p.drawImage(dx, dy, img)

    part(8, 8, 8, 8, 4, 0)          # голова
    part(20, 20, 8, 12, 4, 8)       # тело
    part(44, 20, 4, 12, 0, 8)       # правая рука
    part(4, 20, 4, 12, 4, 20)       # правая нога
    if h >= 64:
        part(36, 52, 4, 12, 12, 8)  # левая рука
        part(20, 52, 4, 12, 8, 20)  # левая нога
    else:                           # старый формат 64x32
        part(44, 20, 4, 12, 12, 8, True)
        part(4, 20, 4, 12, 8, 20, True)
    part(40, 8, 8, 8, 4, 0)         # второй слой головы
    p.end()
    return fig


def figure_pixmap(skin):
    fig = build_figure(skin)
    scaled = fig.scaled(
        96, 192, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation
    )
    return QPixmap.fromImage(scaled)


# ---------- Material You: палитра из выбранного цвета ----------

def make_palette(seed_hex, dark=True):
    seed = QColor(seed_hex)
    h = seed.hslHueF()
    if h < 0:
        h = 0.0

    def tone(t, s):
        return QColor.fromHslF(h, s, t / 100).name()

    if dark:
        return {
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
    return {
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


STYLE_TEMPLATE = """
* { font-family: 'Segoe UI', 'Roboto', sans-serif; font-size: 15px; }
QWidget#root { background: @surface; }
QWidget { color: @on_surface; }
QLabel { background: transparent; }
QLabel#title { font-size: 28px; font-weight: 600; }
QLabel#subtitle { color: @on_surface_variant; }
QLabel#section { font-size: 18px; font-weight: 600; }
QLabel#chip { background: @secondary_container; color: @on_secondary_container;
              padding: 8px 16px; border-radius: 16px; }

QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }

QFrame#card { background: @surface_container; border-radius: 24px; }

QListWidget#nav { background: transparent; border: none; outline: none; }
QListWidget#nav::item { padding: 14px 18px; border-radius: 24px; margin: 3px 0; color: @on_surface_variant; }
QListWidget#nav::item:selected { background: @secondary_container; color: @on_secondary_container; font-weight: 600; }
QListWidget#nav::item:hover:!selected { background: @surface_container_high; }

QLineEdit, QComboBox, QSpinBox {
    background: @surface_container_high; border: none; border-bottom: 2px solid @outline;
    border-top-left-radius: 14px; border-top-right-radius: 14px;
    border-bottom-left-radius: 4px; border-bottom-right-radius: 4px;
    padding: 12px 14px; selection-background-color: @primary_container;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border-bottom: 2px solid @primary; }
QComboBox::drop-down { border: none; width: 28px; }
QComboBox QAbstractItemView { background: @surface_container_high; border-radius: 12px;
    selection-background-color: @primary_container; outline: none; padding: 4px; }

QCheckBox { spacing: 10px; background: transparent; }
QCheckBox::indicator { width: 20px; height: 20px; border-radius: 6px;
                       border: 2px solid @outline; background: transparent; }
QCheckBox::indicator:checked { background: @primary; border: 2px solid @primary; }

QPushButton { background: @primary; color: @on_primary; border: none;
              padding: 12px 22px; border-radius: 22px; font-weight: 600; }
QPushButton:hover { background: @on_primary_container; }
QPushButton:disabled { background: @surface_container_high; color: @outline; }
QPushButton#tonal { background: @secondary_container; color: @on_secondary_container; }
QPushButton#tonal:hover { background: @primary_container; }
QPushButton#big { padding: 18px 26px; border-radius: 28px; font-size: 18px; }

QProgressBar { background: @surface_container_high; border: none; border-radius: 4px;
               height: 8px; text-align: center; color: transparent; }
QProgressBar::chunk { background: @primary; border-radius: 4px; }

QListWidget#modlist { background: @surface_container; border: none; border-radius: 18px; padding: 6px; outline: none; }
QListWidget#modlist::item { padding: 10px; border-radius: 12px; }
QListWidget#modlist::item:selected { background: @primary_container; color: @on_primary_container; }

QPlainTextEdit#console { background: @surface_container; border: none; border-radius: 18px; padding: 10px;
                         font-family: Consolas, 'Cascadia Mono', monospace; font-size: 12px; }

QScrollBar:vertical { background: transparent; width: 10px; }
QScrollBar::handle:vertical { background: @outline; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""


def build_style(seed_hex, dark=True):
    qss = STYLE_TEMPLATE
    for key, value in sorted(make_palette(seed_hex, dark).items(), key=lambda kv: -len(kv[0])):
        qss = qss.replace("@" + key, value)
    return qss


# ---------- Потоки ----------

class FuncThread(QThread):
    """Выполняет любую функцию в фоне (архивы, копирование и т.п.)."""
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


class VersionsThread(QThread):
    done = Signal(list)

    def run(self):
        out = []
        try:
            r = requests.get(MOJANG_MANIFEST, headers=HEADERS, timeout=15)
            r.raise_for_status()
            out = [(v["id"], v["type"]) for v in r.json()["versions"]]
        except Exception:
            pass
        self.done.emit(out)


class SkinThread(QThread):
    done = Signal(bytes)

    def __init__(self, name):
        super().__init__()
        self.name = name

    def run(self):
        data = b""
        try:
            r = requests.get(
                f"https://skinsystem.ely.by/skins/{self.name}.png",
                headers=HEADERS, timeout=10,
            )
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
                json={
                    "username": self.username,
                    "password": self.password,
                    "clientToken": client_token,
                    "requestUser": True,
                },
                headers=HEADERS, timeout=15,
            )
            data = r.json()
            if r.status_code != 200:
                msg = data.get("errorMessage", "неизвестная ошибка")
                if "two factor" in msg.lower():
                    msg = ("включена двухфакторная защита. Введи пароль в формате "
                           "«пароль:код_из_приложения»")
                raise Exception(msg)
            profile = data["selectedProfile"]
            raw = profile["id"]
            dashed = f"{raw[0:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:]}"
            self.done.emit({
                "accessToken": data["accessToken"],
                "clientToken": client_token,
                "name": profile["name"],
                "uuid": dashed,
            })
        except Exception as e:
            self.error.emit(f"Ошибка входа Ely.by: {e}")


class LaunchThread(QThread):
    status = Signal(str)
    progress = Signal(int)
    maximum = Signal(int)
    log = Signal(str)
    account_updated = Signal(dict)
    game_started = Signal()
    game_finished = Signal(str, int, int)   # название сборки, код выхода, секунд игры

    def __init__(self, inst, cfg):
        super().__init__()
        self.inst = inst
        self.cfg = cfg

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
        ely = dict(self.cfg["ely"])
        if not ely.get("accessToken"):
            raise Exception("Сначала войди через Ely.by на вкладке «Аккаунт»")
        self.status.emit("Проверяю сессию Ely.by...")
        r = requests.post(
            f"{ELY_AUTH}/refresh",
            json={"accessToken": ely["accessToken"], "clientToken": ely["clientToken"]},
            headers=HEADERS, timeout=15,
        )
        if r.status_code != 200:
            raise Exception("Сессия Ely.by истекла, войди заново на вкладке «Аккаунт»")
        ely["accessToken"] = r.json()["accessToken"]
        self.account_updated.emit(ely)
        return ely

    def prepare_game(self, callback):
        """Устанавливает нужную версию и возвращает id версии для запуска."""
        version = self.inst["version"]
        loader = self.inst["loader"]
        lib = minecraft_launcher_lib

        if loader == "Сборка":
            return self.inst["launch_id"]

        if loader == "Fabric":
            self.status.emit("Установка Fabric...")
            lib.fabric.install_fabric(version, MINECRAFT_DIR, callback=callback)
            for v in lib.utils.get_installed_versions(MINECRAFT_DIR):
                if v["id"].startswith("fabric-loader") and v["id"].endswith("-" + version):
                    return v["id"]
            raise Exception("Не удалось найти установленный Fabric")

        self.status.emit("Скачивание игры...")
        lib.install.install_minecraft_version(version, MINECRAFT_DIR, callback=callback)

        if loader == "Forge":
            forge_version = lib.forge.find_forge_version(version)
            if forge_version is None:
                raise Exception(f"Для Minecraft {version} нет Forge")
            if not lib.forge.supports_automatic_install(forge_version):
                raise Exception("Эта версия Forge не поддерживает автоматическую установку")
            self.status.emit("Установка Forge (может занять несколько минут)...")
            lib.forge.install_forge_version(forge_version, MINECRAFT_DIR, callback=callback)
            return lib.forge.forge_to_installed_version(forge_version)

        if loader == "OptiFine":
            for v in lib.utils.get_installed_versions(MINECRAFT_DIR):
                if "optifine" in v["id"].lower() and v["id"].startswith(version + "-"):
                    return v["id"]
            raise Exception(
                f"OptiFine для {version} не установлен. Открой вкладку «Сборки» и нажми "
                "«Установить OptiFine (.jar)»"
            )

        return version  # Vanilla

    def run(self):
        try:
            callback = {
                "setStatus": lambda text: self.status.emit(text),
                "setProgress": lambda value: self.progress.emit(value),
                "setMax": lambda value: self.maximum.emit(value),
            }

            jvm_args = [f"-Xmx{self.cfg['ram_gb']}G"]
            jvm_args += self.cfg.get("jvm_args", "").split()

            if self.cfg["account_type"] == "ely":
                ely = self.refresh_ely()
                self.ensure_authlib()
                username, user_uuid, token = ely["name"], ely["uuid"], ely["accessToken"]
                jvm_args.append(f"-javaagent:{AUTHLIB_PATH}={ELY_AUTHLIB_URL}")
            else:
                username = self.cfg["nickname"]
                user_uuid = offline_uuid(username)
                token = ""

            launch_id = self.prepare_game(callback)

            game_dir = instance_dir(self.inst)
            os.makedirs(game_dir, exist_ok=True)
            options = {
                "username": username,
                "uuid": user_uuid,
                "token": token,
                "jvmArguments": jvm_args,
                "gameDirectory": game_dir,
            }
            if self.cfg.get("java_path"):
                options["executablePath"] = self.cfg["java_path"]
            if self.cfg.get("res_w", 0) > 0 and self.cfg.get("res_h", 0) > 0:
                options["customResolution"] = True
                options["resolutionWidth"] = str(self.cfg["res_w"])
                options["resolutionHeight"] = str(self.cfg["res_h"])

            command = minecraft_launcher_lib.command.get_minecraft_command(
                launch_id, MINECRAFT_DIR, options
            )

            self.status.emit("Игра запущена!")
            self.game_started.emit()
            started = time.time()
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.Popen(
                command, cwd=game_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", creationflags=flags,
            )
            for line in proc.stdout:
                self.log.emit(line.rstrip())
            code = proc.wait()
            self.game_finished.emit(self.inst["name"], code, int(time.time() - started))
        except Exception as e:
            self.log.emit(traceback.format_exc())
            self.status.emit(f"Ошибка: {e}")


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
            r = requests.get(
                f"{MODRINTH}/search",
                params={"query": self.query, "facets": json.dumps(facets), "limit": 20},
                headers=HEADERS, timeout=15,
            )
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
        self.loader = loader          # None для ресурспаков и шейдеров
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
        r = requests.get(f"{MODRINTH}/project/{pid}/version", params=params,
                         headers=HEADERS, timeout=15)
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
            download_file(f["url"], path)
        self.installed.append(f["filename"])
        if self.loader:   # зависимости есть смысл тянуть только для модов
            for dep in ver.get("dependencies", []):
                if dep.get("dependency_type") == "required" and dep.get("project_id"):
                    self.install_project(dep["project_id"], depth + 1, seen)
        return True

    def run(self):
        try:
            os.makedirs(self.target_dir, exist_ok=True)
            self.status.emit(f"Ищу файл {self.title}...")
            ok = self.install_project(self.project_id, 0, set())
            if not ok:
                self.status.emit(f"Нет версии «{self.title}» для этой сборки")
                return
            text = "Установлено: " + ", ".join(self.installed)
            if self.missing:
                text += f" (не нашлись зависимости: {len(self.missing)})"
            self.status.emit(text)
        except Exception as e:
            self.status.emit(f"Ошибка установки: {e}")


class UpdateModsThread(QThread):
    """Проверяет моды в папке по хешу и обновляет их до последней версии на Modrinth."""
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
            r = requests.post(
                f"{MODRINTH}/version_files/update",
                json={"hashes": list(files), "algorithm": "sha1",
                      "loaders": [self.loader], "game_versions": [self.version]},
                headers=HEADERS, timeout=30,
            )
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
                download_file(f["url"], new_path)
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

    def __init__(self, existing_names, project_id=None, title="", path=None):
        super().__init__()
        self.existing = set(existing_names)
        self.project_id = project_id
        self.title = title
        self.path = path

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
                r = requests.get(f"{MODRINTH}/project/{self.project_id}/version",
                                 headers=HEADERS, timeout=15)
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
                path, MINECRAFT_DIR, modpack_directory=instance_dir(inst), callback=callback
            )
            inst["launch_id"] = minecraft_launcher_lib.mrpack.get_mrpack_launch_version(path)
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


# ---------- Интерфейс ----------

def make_card():
    card = QFrame()
    card.setObjectName("card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(24, 22, 24, 22)
    lay.setSpacing(12)
    return card, lay


def label(text, name=None):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    return lb


def tonal(text):
    b = QPushButton(text)
    b.setObjectName("tonal")
    return b


def scrollable(page):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(page)
    return area


class NexusLauncher(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("root")
        self.setWindowTitle("NexusLauncher")
        self.resize(1040, 740)
        if os.path.exists(LOGO_PATH):
            self.setWindowIcon(QIcon(LOGO_PATH))
        self.cfg = load_config()
        self.hits = []
        self.pack_hits = []
        self.all_versions = []
        self._threads = []
        self.pack_busy = False

        outer = QHBoxLayout(self)
        outer.setContentsMargins(16, 20, 20, 20)
        outer.setSpacing(16)

        nav_box = QVBoxLayout()
        logo_row = QHBoxLayout()
        if os.path.exists(LOGO_PATH):
            logo_img = QLabel()
            logo_img.setPixmap(QIcon(LOGO_PATH).pixmap(44, 44))
            logo_row.addWidget(logo_img)
        logo_row.addWidget(label("Nexus", "title"))
        logo_row.addStretch()
        nav_box.addLayout(logo_row)

        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(200)
        for name in ["Играть", "Сборки", "Каталог сборок", "Моды", "Консоль", "Аккаунт", "Настройки"]:
            self.nav.addItem(name)
        nav_box.addWidget(self.nav)
        nav_box.addWidget(label(f"v{APP_VERSION}", "subtitle"))
        outer.addLayout(nav_box)

        self.stack = QStackedWidget()
        self.stack.addWidget(self.build_play_page())
        self.stack.addWidget(self.build_instances_page())
        self.stack.addWidget(self.build_catalog_page())
        self.stack.addWidget(self.build_mods_page())
        self.stack.addWidget(self.build_console_page())
        self.stack.addWidget(self.build_account_page())
        self.stack.addWidget(scrollable(self.build_settings_page()))
        outer.addWidget(self.stack, 1)

        self.nav.currentRowChanged.connect(self.on_nav)
        self.nav.setCurrentRow(PAGE_PLAY)

        self.apply_theme()
        self.populate_versions()
        self.refresh_instances()
        self.refresh_account_label()

        vt = VersionsThread()
        vt.done.connect(self.on_versions)
        self.run_thread(vt)

    # --- вспомогательное ---

    def run_thread(self, t):
        self._threads.append(t)
        t.finished.connect(lambda: self._threads.remove(t) if t in self._threads else None)
        t.start()

    def on_nav(self, row):
        self.stack.setCurrentIndex(row)
        if row == PAGE_MODS:
            self.refresh_mods_page()

    def current_instance(self):
        for inst in self.cfg["instances"]:
            if inst["name"] == self.cfg["selected"]:
                return inst
        return self.cfg["instances"][0] if self.cfg["instances"] else None

    # --- страницы ---

    def build_play_page(self):
        page = QWidget()
        root = QHBoxLayout(page)
        root.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(16)
        left.addWidget(label("Играть", "title"))

        chip_row = QHBoxLayout()
        self.account_chip = label("", "chip")
        chip_row.addWidget(self.account_chip)
        chip_row.addStretch()
        left.addLayout(chip_row)

        card, cl = make_card()
        cl.addWidget(label("Сборка", "section"))
        self.instance_box = QComboBox()
        self.instance_box.currentIndexChanged.connect(self.on_instance_changed)
        cl.addWidget(self.instance_box)
        self.instance_info = label("", "subtitle")
        self.instance_info.setWordWrap(True)
        cl.addWidget(self.instance_info)
        left.addWidget(card)

        self.play_btn = QPushButton("Играть")
        self.play_btn.setObjectName("big")
        self.play_btn.clicked.connect(self.play)
        left.addWidget(self.play_btn)

        self.bar = QProgressBar()
        left.addWidget(self.bar)
        self.status_label = label("Готов к запуску", "subtitle")
        self.status_label.setWordWrap(True)
        left.addWidget(self.status_label)
        left.addStretch()
        root.addLayout(left, 1)

        skin_card, sl = make_card()
        skin_card.setFixedWidth(240)
        self.skin_label = QLabel()
        self.skin_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.skin_label.setPixmap(figure_pixmap(None))
        sl.addWidget(self.skin_label)
        self.skin_name = label("", "section")
        self.skin_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sl.addWidget(self.skin_name)
        self.skin_hint = label("", "subtitle")
        self.skin_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.skin_hint.setWordWrap(True)
        sl.addWidget(self.skin_hint)
        root.addWidget(skin_card, 0, Qt.AlignmentFlag.AlignTop)
        return page

    def build_instances_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(14)
        lay.addWidget(label("Сборки", "title"))
        lay.addWidget(label("Каждая сборка — отдельная папка с модами, мирами и настройками.", "subtitle"))

        self.inst_list = QListWidget()
        self.inst_list.setObjectName("modlist")
        lay.addWidget(self.inst_list, 1)

        row = QHBoxLayout()
        for text, fn in [
            ("Открыть папку", self.open_instance_folder),
            ("Дублировать", self.clone_instance),
            ("Копия миров", self.backup_worlds),
            ("Экспорт ZIP", self.export_instance),
            ("Удалить", self.delete_instance),
        ]:
            b = tonal(text)
            b.clicked.connect(fn)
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
        b_create = QPushButton("Создать")
        b_create.clicked.connect(self.create_instance)
        r2.addWidget(b_create)
        b_import = tonal("Импорт .mrpack")
        b_import.clicked.connect(self.import_mrpack)
        r2.addWidget(b_import)
        b_opti = tonal("Установить OptiFine (.jar)")
        b_opti.clicked.connect(self.install_optifine)
        r2.addWidget(b_opti)
        r2.addStretch()
        cl.addLayout(r2)

        self.list_status = label("", "subtitle")
        self.list_status.setWordWrap(True)
        cl.addWidget(self.list_status)
        lay.addWidget(card)
        return page

    def build_catalog_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(14)
        lay.addWidget(label("Каталог сборок", "title"))
        lay.addWidget(label("Готовые сборки с Modrinth. Установятся как новая сборка.", "subtitle"))

        row = QHBoxLayout()
        self.pack_search = QLineEdit()
        self.pack_search.setPlaceholderText("Название сборки, например fabulously optimized")
        self.pack_search.returnPressed.connect(self.search_packs)
        row.addWidget(self.pack_search)
        btn = QPushButton("Поиск")
        btn.clicked.connect(self.search_packs)
        row.addWidget(btn)
        lay.addLayout(row)

        self.pack_list = QListWidget()
        self.pack_list.setObjectName("modlist")
        lay.addWidget(self.pack_list, 1)

        self.pack_install_btn = QPushButton("Установить выбранную сборку")
        self.pack_install_btn.clicked.connect(self.install_pack)
        lay.addWidget(self.pack_install_btn)

        self.pack_bar = QProgressBar()
        lay.addWidget(self.pack_bar)
        self.pack_status = label("", "subtitle")
        self.pack_status.setWordWrap(True)
        lay.addWidget(self.pack_status)
        return page

    def build_mods_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(10)
        lay.addWidget(label("Моды, ресурспаки, шейдеры", "title"))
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
        btn = QPushButton("Поиск")
        btn.clicked.connect(self.search_mods)
        row.addWidget(btn)
        lay.addLayout(row)

        self.mod_list = QListWidget()
        self.mod_list.setObjectName("modlist")
        lay.addWidget(self.mod_list, 1)

        install = QPushButton("Установить выбранное (с зависимостями)")
        install.clicked.connect(self.install_mod)
        lay.addWidget(install)

        self.mods_status = label("", "subtitle")
        self.mods_status.setWordWrap(True)
        lay.addWidget(self.mods_status)

        lay.addWidget(label("Установлено в этой сборке", "section"))
        self.installed_list = QListWidget()
        self.installed_list.setObjectName("modlist")
        lay.addWidget(self.installed_list, 1)

        row2 = QHBoxLayout()
        self.toggle_btn = tonal("Вкл/выкл мод")
        self.toggle_btn.clicked.connect(self.toggle_mod)
        row2.addWidget(self.toggle_btn)
        self.update_btn = tonal("Обновить моды")
        self.update_btn.clicked.connect(self.update_mods)
        row2.addWidget(self.update_btn)
        rm = tonal("Удалить")
        rm.clicked.connect(self.remove_mod)
        row2.addWidget(rm)
        folder = tonal("Открыть папку")
        folder.clicked.connect(self.open_content_folder)
        row2.addWidget(folder)
        row2.addStretch()
        lay.addLayout(row2)
        return page

    def build_console_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(12)
        lay.addWidget(label("Консоль", "title"))
        lay.addWidget(label("Вывод игры в реальном времени. Если игра вылетела, причина будет здесь.", "subtitle"))
        self.console = QPlainTextEdit()
        self.console.setObjectName("console")
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(5000)
        lay.addWidget(self.console, 1)

        row = QHBoxLayout()
        b1 = tonal("Очистить")
        b1.clicked.connect(self.console.clear)
        row.addWidget(b1)
        b2 = tonal("Копировать всё")
        b2.clicked.connect(lambda: QApplication.clipboard().setText(self.console.toPlainText()))
        row.addWidget(b2)
        b3 = tonal("Открыть папку логов")
        b3.clicked.connect(self.open_logs_folder)
        row.addWidget(b3)
        row.addStretch()
        lay.addLayout(row)
        return page

    def build_account_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(16)
        lay.addWidget(label("Аккаунт", "title"))

        card1, c1 = make_card()
        c1.addWidget(label("Вход по нику", "section"))
        c1.addWidget(label("Без проверки. Подходит для одиночной игры и серверов в офлайн-режиме.", "subtitle"))
        self.nick_input = QLineEdit(self.cfg["nickname"])
        self.nick_input.setPlaceholderText("Никнейм")
        c1.addWidget(self.nick_input)
        b1 = QPushButton("Использовать этот ник")
        b1.clicked.connect(self.use_offline)
        c1.addWidget(b1)
        lay.addWidget(card1)

        card2, c2 = make_card()
        c2.addWidget(label("Ely.by", "section"))
        c2.addWidget(label("Скины и серверы Ely.by. Пароль не сохраняется, хранится только токен.", "subtitle"))
        self.ely_login = QLineEdit()
        self.ely_login.setPlaceholderText("Ник или e-mail")
        c2.addWidget(self.ely_login)
        self.ely_pass = QLineEdit()
        self.ely_pass.setPlaceholderText("Пароль")
        self.ely_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.ely_pass.returnPressed.connect(self.login_ely)
        c2.addWidget(self.ely_pass)
        self.ely_btn = QPushButton("Войти через Ely.by")
        self.ely_btn.clicked.connect(self.login_ely)
        c2.addWidget(self.ely_btn)
        self.ely_status = label("", "subtitle")
        self.ely_status.setWordWrap(True)
        c2.addWidget(self.ely_status)
        lay.addWidget(card2)
        lay.addStretch()
        return page

    def build_settings_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(16)
        lay.addWidget(label("Настройки", "title"))

        # --- игра ---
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

        cl.addWidget(label("Путь к Java (пусто — использовать Java из игры или системную)", "subtitle"))
        jrow = QHBoxLayout()
        self.java_input = QLineEdit(self.cfg["java_path"])
        self.java_input.setPlaceholderText("Например: C:\\Program Files\\Eclipse Adoptium\\jdk-21\\bin\\java.exe")
        self.java_input.editingFinished.connect(self.save_java)
        jrow.addWidget(self.java_input)
        jb = tonal("Обзор")
        jb.clicked.connect(self.browse_java)
        jrow.addWidget(jb)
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

        # --- оформление ---
        card2, c2 = make_card()
        c2.addWidget(label("Оформление", "section"))
        c2.addWidget(label("Вся палитра строится из выбранного цвета, как в Material You.", "subtitle"))
        self.theme_box = QComboBox()
        self.theme_box.addItems(["Тёмная тема", "Светлая тема"])
        self.theme_box.setCurrentIndex(0 if self.cfg["theme"] == "dark" else 1)
        self.theme_box.currentIndexChanged.connect(self.change_theme)
        c2.addWidget(self.theme_box)

        swatches = QHBoxLayout()
        for color in COLOR_PRESETS:
            b = QPushButton()
            b.setFixedSize(36, 36)
            b.setStyleSheet(f"QPushButton {{ background: {color}; border-radius: 18px; padding: 0; }}"
                            f"QPushButton:hover {{ border: 3px solid white; }}")
            b.clicked.connect(lambda _=False, c=color: self.set_color(c))
            swatches.addWidget(b)
        custom = tonal("Свой цвет...")
        custom.clicked.connect(self.pick_color)
        swatches.addWidget(custom)
        swatches.addStretch()
        c2.addLayout(swatches)
        lay.addWidget(card2)

        # --- прочее ---
        card3, c3 = make_card()
        c3.addWidget(label("О программе", "section"))
        c3.addWidget(label(f"NexusLauncher v{APP_VERSION}. Данные лежат в: {MINECRAFT_DIR}", "subtitle"))
        c3.addWidget(label("Не является официальным продуктом Minecraft. Не одобрено и не связано с Mojang или Microsoft.", "subtitle"))
        for i in range(c3.count()):
            w = c3.itemAt(i).widget()
            if isinstance(w, QLabel):
                w.setWordWrap(True)
        b = tonal("Открыть папку лаунчера")
        b.clicked.connect(lambda: open_folder(MINECRAFT_DIR))
        c3.addWidget(b)
        lay.addWidget(card3)
        lay.addStretch()
        return page

    # --- тема и настройки ---

    def apply_theme(self):
        self.setStyleSheet(build_style(self.cfg["seed_color"], self.cfg["theme"] == "dark"))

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

    # --- версии ---

    def on_versions(self, versions):
        if versions:
            self.all_versions = versions
            self.populate_versions()

    def populate_versions(self):
        kind = self.filter_box.currentText()
        types = {
            "Релизы": {"release"},
            "Снапшоты": {"snapshot"},
            "Старые (beta/alpha)": {"old_beta", "old_alpha"},
            "Все": None,
        }[kind]
        self.new_version.clear()
        if self.all_versions:
            ids = [i for i, t in self.all_versions if types is None or t in types]
        else:
            ids = ["1.21.1", "1.20.1", "1.19.4", "1.18.2", "1.16.5", "1.12.2", "1.8.9"]
        self.new_version.addItems(ids)

    # --- сборки ---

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
            self.inst_list.addItem(f"{inst['name']} — {inst['version']} · {inst['loader']}{extra}")

    def update_instance_info(self):
        inst = self.current_instance()
        if not inst:
            self.instance_info.setText("Нет сборок. Создай её на вкладке «Сборки».")
            return
        text = f"Minecraft {inst['version']} · {inst['loader']}"
        if inst.get("playtime"):
            text += f"\nВремя в игре: {fmt_time(inst['playtime'])}"
        if inst.get("last_played"):
            text += f" · последний запуск {inst['last_played']}"
        self.instance_info.setText(text)

    def on_instance_changed(self, idx):
        if idx < 0:
            return
        self.cfg["selected"] = self.instance_box.currentText()
        save_config(self.cfg)
        self.update_instance_info()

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

    def selected_list_instance(self):
        row = self.inst_list.currentRow()
        if row < 0:
            self.list_status.setText("Сначала выбери сборку в списке")
            return None
        return self.cfg["instances"][row]

    def open_instance_folder(self):
        inst = self.selected_list_instance()
        if inst:
            open_folder(instance_dir(inst))

    def clone_instance(self):
        inst = self.selected_list_instance()
        if not inst:
            return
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

    def backup_worlds(self):
        inst = self.selected_list_instance()
        if not inst:
            return
        saves = os.path.join(instance_dir(inst), "saves")
        if not os.path.isdir(saves) or not os.listdir(saves):
            self.list_status.setText("В этой сборке пока нет миров")
            return
        os.makedirs(BACKUPS_DIR, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base = os.path.join(BACKUPS_DIR, f"{safe_name(inst['name'])}_{stamp}")
        self.list_status.setText("Создаю копию миров...")
        t = FuncThread(lambda: shutil.make_archive(base, "zip", saves))
        t.done.connect(lambda p: self.list_status.setText(f"Копия миров сохранена: {p}"))
        t.error.connect(self.list_status.setText)
        self.run_thread(t)

    def export_instance(self):
        inst = self.selected_list_instance()
        if not inst:
            return
        src = instance_dir(inst)
        if not os.path.isdir(src):
            self.list_status.setText("Папка сборки ещё не создана: сначала запусти её")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Экспорт сборки", f"{safe_name(inst['name'])}.zip", "ZIP (*.zip)")
        if not path:
            return
        base = path[:-4] if path.lower().endswith(".zip") else path
        self.list_status.setText("Упаковываю сборку...")
        t = FuncThread(lambda: shutil.make_archive(base, "zip", src))
        t.done.connect(lambda p: self.list_status.setText(f"Сборка экспортирована: {p}"))
        t.error.connect(self.list_status.setText)
        self.run_thread(t)

    def delete_instance(self):
        inst = self.selected_list_instance()
        if not inst:
            return
        if len(self.cfg["instances"]) == 1:
            self.list_status.setText("Нельзя удалить последнюю сборку")
            return
        answer = QMessageBox.question(
            self, "Удаление сборки",
            f"Удалить сборку «{inst['name']}» вместе с файлами (миры, моды)?\n"
            "Нет — убрать из списка, но оставить файлы.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            | QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Cancel:
            return
        if answer == QMessageBox.StandardButton.Yes:
            shutil.rmtree(instance_dir(inst), ignore_errors=True)
        self.cfg["instances"].remove(inst)
        if self.cfg["selected"] == inst["name"]:
            self.cfg["selected"] = self.cfg["instances"][0]["name"]
        save_config(self.cfg)
        self.refresh_instances()
        self.list_status.setText("Сборка удалена")

    # --- импорт и каталог сборок ---

    def start_mrpack(self, project_id=None, title="", path=None, status_label=None):
        if self.pack_busy:
            return
        self.pack_busy = True
        status_label = status_label or self.pack_status
        names = [i["name"] for i in self.cfg["instances"]]
        t = MrpackThread(names, project_id=project_id, title=title, path=path)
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
        self.pack_status.setText(f"Сборка «{inst['name']}» установлена. Запускай её на вкладке «Играть».")
        self.list_status.setText(f"Сборка «{inst['name']}» установлена.")

    def import_mrpack(self):
        path, _ = QFileDialog.getOpenFileName(self, "Выбери файл сборки", "", "Modrinth pack (*.mrpack)")
        if path:
            self.list_status.setText("Устанавливаю сборку...")
            self.start_mrpack(path=path, status_label=self.list_status)

    def search_packs(self):
        self.pack_status.setText("Ищу сборки...")
        t = SearchThread(self.pack_search.text(), "modpack")
        t.done.connect(self.show_packs)
        t.error.connect(self.pack_status.setText)
        self.run_thread(t)

    def show_packs(self, hits):
        self.pack_hits = hits
        self.pack_list.clear()
        for h in hits:
            self.pack_list.addItem(f"{h['title']} — {h['description'][:70]}")
        self.pack_status.setText(f"Найдено сборок: {len(hits)}")

    def install_pack(self):
        row = self.pack_list.currentRow()
        if row < 0:
            self.pack_status.setText("Сначала выбери сборку в списке")
            return
        hit = self.pack_hits[row]
        self.start_mrpack(project_id=hit["project_id"], title=hit["title"])

    # --- OptiFine ---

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
            f"{MINECRAFT_DIR} и нажми Install. Потом создай сборку: версия {mc_version}, загрузчик OptiFine."
        )

    # --- скин и аккаунт ---

    def refresh_account_label(self):
        if self.cfg["account_type"] == "ely" and self.cfg["ely"].get("name"):
            name = self.cfg["ely"]["name"]
            self.account_chip.setText(f"Ely.by · {name}")
            self.skin_name.setText(name)
            self.skin_hint.setText("Скин Ely.by")
            t = SkinThread(name)
            t.done.connect(self.on_skin)
            self.run_thread(t)
        else:
            self.account_chip.setText(f"Офлайн · {self.cfg['nickname']}")
            self.skin_name.setText(self.cfg["nickname"])
            self.skin_hint.setText("Скин по умолчанию. Войди через Ely.by, чтобы увидеть свой.")
            self.skin_label.setPixmap(figure_pixmap(None))

    def on_skin(self, data):
        img = QImage()
        if data and img.loadFromData(data):
            self.skin_label.setPixmap(figure_pixmap(img))
        else:
            self.skin_label.setPixmap(figure_pixmap(None))
            self.skin_hint.setText("У этого аккаунта нет скина на Ely.by, показан Стив.")

    def use_offline(self):
        nick = self.nick_input.text().strip()
        if not (3 <= len(nick) <= 16) or not nick.replace("_", "").isalnum():
            self.status_label.setText("Ник: 3–16 символов, латиница, цифры и _")
            self.nav.setCurrentRow(PAGE_PLAY)
            return
        self.cfg["nickname"] = nick
        self.cfg["account_type"] = "offline"
        save_config(self.cfg)
        self.refresh_account_label()
        self.status_label.setText(f"Аккаунт: офлайн, ник {nick}")
        self.nav.setCurrentRow(PAGE_PLAY)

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
        self.cfg["ely"] = data
        self.cfg["account_type"] = "ely"
        save_config(self.cfg)
        self.refresh_account_label()
        self.ely_status.setText(f"Вход выполнен: {data['name']}")

    def on_ely_error(self, msg):
        self.ely_btn.setEnabled(True)
        self.ely_status.setText(msg)

    def on_account_updated(self, ely):
        self.cfg["ely"] = ely
        save_config(self.cfg)

    # --- запуск ---

    def play(self):
        inst = self.current_instance()
        if not inst:
            self.status_label.setText("Сначала создай сборку на вкладке «Сборки»")
            return
        self.play_btn.setEnabled(False)
        self.console.clear()
        t = LaunchThread(dict(inst), copy.deepcopy(self.cfg))
        t.status.connect(self.status_label.setText)
        t.progress.connect(self.bar.setValue)
        t.maximum.connect(self.bar.setMaximum)
        t.log.connect(self.console.appendPlainText)
        t.account_updated.connect(self.on_account_updated)
        t.game_started.connect(self.on_game_started)
        t.game_finished.connect(self.on_game_finished)
        t.finished.connect(lambda: self.play_btn.setEnabled(True))
        self.run_thread(t)

    def on_game_started(self):
        if self.cfg["hide_launcher"]:
            self.showMinimized()

    def on_game_finished(self, name, code, seconds):
        for inst in self.cfg["instances"]:
            if inst["name"] == name:
                inst["playtime"] = inst.get("playtime", 0) + seconds
                inst["last_played"] = datetime.now().strftime("%d.%m.%Y %H:%M")
        save_config(self.cfg)
        self.refresh_instances()
        if self.isMinimized():
            self.showNormal()
        self.activateWindow()
        if code == 0:
            self.status_label.setText(f"Игра закрыта. Сессия: {fmt_time(seconds)}")
        else:
            self.status_label.setText(
                f"Игра завершилась с ошибкой (код {code}). Подробности во вкладке «Консоль».")
            self.nav.setCurrentRow(PAGE_CONSOLE)

    def open_logs_folder(self):
        inst = self.current_instance()
        if inst:
            open_folder(os.path.join(instance_dir(inst), "logs"))

    # --- моды, ресурспаки, шейдеры ---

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
        self.mods_header.setText(text + " Сборку можно выбрать на вкладке «Играть».")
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
            return None, None
        return os.path.join(self.content_dir(inst), item.data(Qt.ItemDataRole.UserRole)), item

    def remove_mod(self):
        path, item = self.selected_installed_file()
        if not path:
            return
        try:
            os.remove(path)
            self.mods_status.setText(f"Удалено: {os.path.basename(path)}")
        except OSError as e:
            self.mods_status.setText(f"Не удалось удалить: {e}")
        self.refresh_installed_mods()

    def toggle_mod(self):
        path, item = self.selected_installed_file()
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
        self.mod_list.clear()
        for h in hits:
            self.mod_list.addItem(f"{h['title']} — {h['description'][:70]}")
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
        t = InstallModThread(hit["project_id"], hit["title"], inst["version"] or None,
                             loader, self.content_dir(inst))
        t.status.connect(self.mods_status.setText)
        t.finished.connect(self.refresh_installed_mods)
        self.run_thread(t)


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
