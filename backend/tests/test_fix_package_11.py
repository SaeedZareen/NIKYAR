"""بسته‌ی اصلاحی ۱۱: شمارش حساب — پیام و توالی عملیات ورود سازمانی و پاسخ بازیابی گذرواژه وجود حساب را لو نمی‌دهند.

بدون گذرواژه‌ی درست، حساب سازمانیِ خارج از گروه مجاز، حساب ناموجود و گذرواژه‌ی نادرستِ حساب داخل گروه
باید پاسخ یکسان بگیرند و همان توالی اتصال‌های LDAP را طی کنند (جست‌وجو + یک تلاش bind).
پس از گذرواژه‌ی درست، پیام گروه مجاز و ورود سالم می‌مانند (کنترل منفی).
پاسخ بازیابی گذرواژه در هر حالت یکسان است (موبایل همیشه خالی، حتی اگر پیامک کد نرسد) و مسیر واقعی
بازیابی صاحب حساب با کد پیامکی سالم می‌ماند.
"""

import pytest

from core.accounts import challenges, directory
from core.accounts.models import User
from core.messaging.models import Delivery
from core.messaging.providers import DeliveryError
from core.settings.models import SettingsValue
from tests.test_directory import STAFF, ad  # noqa: F401
from tests.test_directory import login as ldap_login
from tests.test_login_codes import client, csrf, login, sms, system  # noqa: F401

pytestmark = pytest.mark.django_db
GENERIC = "نام کاربری یا گذرواژه درست نیست."


def test_ldap_without_correct_password_reveals_nothing(ad, monkeypatch):  # noqa: F811
    SettingsValue.objects.filter(section="directory").update(values={**ad, "allowed_groups": [STAFF]})
    connects = []
    real_connect = directory.connect

    def counting_connect(cfg, user, password):
        connects.append(user)
        return real_connect(cfg, user, password)

    monkeypatch.setattr(directory, "connect", counting_connect)

    probes = {}
    for username, password in [("guest", "wrong"), ("nobody", "wrong"), ("ali.r", "wrong")]:
        before = len(connects)
        r = ldap_login(username, password)[1]
        probes[username] = (r.status_code, r.json()["detail"], len(connects) - before)

    # هر سه حالت: همان وضعیت، همان متن، همان شمار اتصال LDAP (حساب جست‌وجو + یک bind)
    assert probes == {name: (400, GENERIC, 2) for name in ("guest", "nobody", "ali.r")}
    assert not User.objects.filter(username__in=("guest", "ali.r")).exists()

    # کنترل منفی: با گذرواژه‌ی درست، پیام گروه مجاز و ورود سالم سر جایشان است
    r = ldap_login("guest", "Guest-Pass-1")[1]
    assert r.status_code == 400 and "گروه‌های مجاز" in r.json()["detail"]
    assert not User.objects.filter(username="guest").exists()
    assert ldap_login("ali.r", "Win-Pass-1")[1].status_code == 200


def test_password_reset_answer_is_the_same_for_every_username(make_user, sms):  # noqa: F811
    system()
    make_user("forgetful", mobile="09121112233")
    make_user("nomobile")
    make_user("orguser", mobile="09121112233", auth_source=User.AuthSource.LDAP)
    c = client()

    answers = {}
    for username in ("forgetful", "nomobile", "orguser", "nobody"):
        r = c.post("/api/auth/password-reset/", {"username": username}, format="json", **csrf(c))
        answers[username] = (r.status_code, sorted(r.json()), r.json()["mobile"], bool(r.json()["token"]))
    assert answers == {name: (200, ["mobile", "token"], "", True) for name in answers}

    # کنترل منفی: کد واقعاً فقط برای صاحب حساب محلی دارای موبایل رفت و بازیابی کامل می‌شود
    assert Delivery.objects.filter(kind="accounts.reset_code").count() == 1
    token = c.post("/api/auth/password-reset/", {"username": "forgetful"}, format="json", **csrf(c)).json()["token"]
    r = c.put("/api/auth/password-reset/", {"token": token, "code": sms(), "new_password": "Brand-New-2026"}, format="json", **csrf(c))
    assert r.status_code == 204
    assert login(client(), "forgetful", "Brand-New-2026").status_code == 200


def test_password_reset_answer_is_the_same_when_the_sms_fails(make_user, sms, monkeypatch):  # noqa: F811
    system()
    make_user("forgetful", mobile="09121112233")

    def broken(*args, **kwargs):
        raise DeliveryError("gateway down")

    monkeypatch.setattr(challenges, "send_direct", broken)
    c = client()
    for username in ("forgetful", "nobody"):
        r = c.post("/api/auth/password-reset/", {"username": username}, format="json", **csrf(c))
        assert r.status_code == 200 and r.json()["mobile"] == "" and r.json()["token"]
