"""زنجیره‌ی تأمین و نصب (بسته‌ی اصلاحی ۹): نسخه‌ی دقیق وابستگی‌ها، کف‌های امنیتی و سلامت فایل‌های نصب در مخزن.

این تست‌ها عمداً فایل‌های خود مخزن را می‌خوانند: نسخه‌ی تحویلی به مشتری باید از روی مخزن قابل اثبات باشد،
و بیت اجرایی install.sh و پایان‌خط LF فایل‌های .bat در blob مخزن نباید در تحویل (مثلاً کامیت snapshot) گم شود.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"

# کف‌های امنیتی شناخته‌شده (ممیزی A5، 2026-12-17): پایین‌تر از این‌ها نسخه‌ی آسیب‌پذیر است.
SECURITY_FLOORS = {
    "django": (5, 2, 20),
    "djangorestframework": (3, 18, 2),
    "cryptography": (50,),
    "whitenoise": (6, 12),
}


def version_tuple(text):
    return tuple(int(part) for part in re.findall(r"\d+", text))


def read_requirements(path):
    """نام نرمال‌شده -> نسخه‌ی دقیق؛ هر خط بدون pin دقیق خطاست."""
    pins = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("-r "):
            pins.update(read_requirements(path.parent / line[3:].strip()))
            continue
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)(\[[^\]]+\])?==([^\s;]+)(\s*;.*)?", line)
        assert match, f"{path.name}: وابستگی بدون نسخه‌ی دقیق: {line}"
        pins[re.sub(r"[-_.]+", "-", match[1]).lower()] = match[3]
    return pins


def test_backend_dependencies_are_exactly_pinned_above_security_floors():
    pins = read_requirements(BACKEND / "requirements.txt")
    assert len(pins) == 15
    for name, floor in SECURITY_FLOORS.items():
        assert version_tuple(pins[name]) >= floor, f"{name}=={pins[name]} پایین‌تر از کف امنیتی است"


def test_backend_lock_pins_the_whole_tree_and_install_uses_it():
    direct = read_requirements(BACKEND / "requirements.txt")
    lock = read_requirements(BACKEND / "requirements-lock.txt")
    for name, version in direct.items():
        assert lock.get(name) == version, f"{name} در قفل نیست یا نسخه‌اش با requirements.txt فرق دارد"
    # وابستگی‌های غیرمستقیم هم قفل‌اند، نه فقط مستقیم‌ها
    assert {"asgiref", "sqlparse", "cffi", "psycopg-binary", "pyyaml"} <= set(lock)
    assert len(lock) > len(direct)
    for script in ("install.sh", "install.bat"):
        assert "requirements-lock.txt" in (ROOT / script).read_text(encoding="utf-8"), script
    assert "requirements-lock.txt" in (BACKEND / "update.py").read_text(encoding="utf-8")


def test_dev_dependencies_are_exactly_pinned():
    pins = read_requirements(BACKEND / "requirements-dev.txt")
    assert {"pytest", "pytest-django", "ruff"} <= set(pins)


def test_vite_is_at_or_above_the_fixed_version():
    # CVE-2026-140097 (اجرای کد از راه دور در سرور توسعه، بهره‌برداری فعال): اصلاح در Vite 8.3.7 و rolldown 1.2.18
    package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert version_tuple(package["devDependencies"]["vite"]) >= (8, 3, 7)
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    assert version_tuple(lock["packages"]["node_modules/vite"]["version"]) >= (8, 3, 7)
    rolldown = lock["packages"].get("node_modules/rolldown")
    if rolldown:
        assert version_tuple(rolldown["version"]) >= (1, 2, 18)


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True)


@pytest.mark.skipif(git("rev-parse", "--git-dir").returncode != 0, reason="مخزن git نیست")
def test_install_scripts_keep_executable_bit_and_lf_blobs_in_the_index():
    # ایندکس سنجیده می‌شود نه نسخه‌ی کاری: روی ویندوز فایل .bat در نسخه‌ی کاری CRLF است و درست هم هست؛
    # blob مخزن باید LF باشد وگرنه کلون تازه از اول «دست‌خورده» دیده می‌شود و به‌روزرسانی رد می‌شود.
    for script in ("install.sh", "service.sh", "update.sh"):
        mode = git("ls-files", "-s", script).stdout.decode().split()[0]
        assert mode == "100755", f"{script} بیت اجرایی ندارد (mode={mode})؛ ./install.sh روی کلون تازه نمی‌ایستد"
    for bat in git("ls-files", "*.bat").stdout.decode().split():
        blob = git("show", f":{bat}").stdout
        assert b"\r\n" not in blob, f"{bat} در مخزن با CRLF ذخیره شده؛ کلون تازه کثیف و به‌روزرسانی رد می‌شود"
    attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "*.bat text eol=crlf" in attributes
    assert "*.sh text eol=lf" in attributes
