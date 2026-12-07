"""api 호출 함수. 화면(views)은 이 함수로만 api 를 부른다.

돌려주는 값: (데이터, 에러 메시지) — 둘 중 하나는 None.
"""
import httpx
from django.conf import settings
from django.http import Http404


def call(method: str, path: str, timeout: float = 10, **kw):
    """api 를 부르고 (데이터, None) 또는 (None, 에러 메시지) 를 돌려준다. 404 는 Http404 로 올린다"""
    try:
        r = httpx.request(method, f"{settings.API_BASE}{path}", timeout=timeout, **kw)
    except httpx.TimeoutException:
        return None, "판단이 너무 오래 걸려서 중단했어요. 잠시 뒤 다시 시도해 주세요."
    except httpx.HTTPError:
        return None, "api 서버에 연결하지 못했어요. api 가 켜져 있는지 확인해 주세요."
    if r.status_code == 404:
        raise Http404
    if r.status_code >= 400:
        try:
            msg = r.json().get("error")
        except ValueError:
            msg = None
        return None, msg or f"api 오류 ({r.status_code})"
    return r.json(), None
