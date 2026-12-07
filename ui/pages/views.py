"""화면 연결만 한다: api 를 부르고 템플릿에 넘긴다.

/  입력  →  /results  결과(목록 | 지도 탭)  →  /results/{id}  상세
"""
import hashlib
import json

from django.core.cache import cache
from django.shortcuts import redirect, render

from pages import api

VERDICTS = [("해당", "해당돼요", "ok"), ("아마 해당", "아마 해당돼요", "maybe"), ("확인 필요", "확인이 필요해요", "chk")]
RESULT_TTL = 60 * 60   # 같은 상황이면 1시간 동안 AI 판단을 다시 안 한다 (상세에서 돌아오기, 탭 바꾸기)


def index(request):
    """입력 화면. 고를 수 있는 항목을 api 에서 받아 그린다"""
    filters, err = api.call("GET", "/options")
    return render(request, "index.html", {"opts": filters, "error": err})


def _recommend(profile):
    """api 의 POST /results 를 부른다. 같은 상황이면 1시간 동안 캐시에서 꺼낸다. (데이터, 에러) 를 돌려준다"""
    key = "rec:" + hashlib.sha256(json.dumps(profile, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    data = cache.get(key)
    if data is None:
        data, err = api.call("POST", "/results", timeout=300, json=profile)
        if err:
            return None, err
        cache.set(key, data, RESULT_TTL)
    return data, None


def results(request):
    """POST: 입력한 상황을 세션(쿠키)에 저장하고 GET 으로 넘긴다. GET: 결과 (?view=list|map)."""
    if request.method == "POST":
        q = request.POST
        try:
            age = int(q.get("age", ""))
        except ValueError:
            age = None
        request.session["profile"] = {
            "district": q.get("district"), "age": age, "sex": q.get("sex") or None,
            "income": q.get("income") or None, "codes": q.getlist("codes"),
        }
        return redirect("results")

    profile = request.session.get("profile")
    if not profile or not profile.get("district") or profile.get("age") is None:
        return redirect("index")

    view = "map" if request.GET.get("view") == "map" else "list"
    data, err = _recommend(profile)
    filters, _ = api.call("GET", "/options")
    tags = [profile["district"], f"만 {profile['age']}세"]
    if filters:
        if profile["income"]:
            tags.append(filters["income"].get(profile["income"], ""))
        tags += [filters["codes"].get(c, c) for c in profile["codes"]]

    groups, counts = [], {}
    if data:
        counts = data["counts"]
        for key, title, tone in VERDICTS:
            items = [i for i in data["items"] if i["verdict"] == key]
            if items:
                groups.append({"key": key, "title": title, "tone": tone, "items": items})
    return render(request, "results.html", {
        "view": view, "error": err, "data": data, "tags": tags, "groups": groups,
        "count_yes": counts.get("해당", 0), "count_maybe": counts.get("아마 해당", 0),
        "count_check": counts.get("확인 필요", 0), "count_no": counts.get("해당 안 됨", 0),
    })


def detail(request, benefit_id):
    """지원금 하나의 상세 화면"""
    b, err = api.call("GET", f"/results/{benefit_id}")
    return render(request, "detail.html", {"b": b, "error": err})
