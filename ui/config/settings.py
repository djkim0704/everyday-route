"""지원금 찾기 ui (Django) 설정. DB 없이 api 만 부른다."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-not-secret")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")

INSTALLED_APPS = ["django.contrib.staticfiles"]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "pages" / "templates"],
    "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
}]

DATABASES = {}
SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"   # 입력한 상황은 쿠키에만

LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "Asia/Seoul"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "pages" / "css"]

API_BASE = os.environ.get("API_BASE", "http://127.0.0.1:8001")


def _env(name: str) -> str:
    """환경변수, 없으면 프로젝트 폴더 .env 에서"""
    if os.environ.get(name):
        return os.environ[name]
    path = BASE_DIR.parent / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


# 카카오 지도 JavaScript 키 (브라우저에 나가는 키라 카카오 콘솔의 Web 도메인 등록으로 막는다)
KAKAO_JS_KEY = _env("KAKAO_JS_KEY")
