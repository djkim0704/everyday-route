"""화면 연결만 한다: api 를 부르고 템플릿에 넘긴다.

/  입력  →  /results  결과(목록 | 지도 탭)  →  /results/{id}  상세
결과는 api 가 백그라운드로 판단하고, 화면은 /results/part 를 1초마다 불러 쌓인 결과로 바꾼다.
판단이 끝나면 많이 빠진 정보를 묻고(/results/refine), 답하면 불확실한 것만 다시 판단한다.
"""
import json
from django.core.cache import cache
from django.conf import settings
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render

from pages import api

VERDICTS = [("해당", "해당돼요", "ok"), ("아마 해당", "아마 해당돼요", "maybe"), ("확인 필요", "확인이 필요해요", "chk")]


def _options():
    """입력 항목 (api /options). 자주 부르니 10분 동안 캐시"""
    data = cache.get("options")
    if data is None:
        data, err = api.call("GET", "/options")
        if err:
            return None, err
        cache.set("options", data, 600)
    return data, None


def index(request):
    """입력 화면. 고를 수 있는 항목을 api 에서 받아 그린다"""
    filters, err = _options()
    return render(request, "index.html", {"opts": filters, "error": err})


def _profile(request):
    """세션에 저장한 상황. 없거나 빠진 값이 있으면 None"""
    p = request.session.get("profile")
    if not p or not p.get("district") or p.get("age") is None:
        return None
    return p


def _body(data, profile, view):
    """결과 본문(_results_body.html)에 넘길 값: 판정별 묶음, 개수, 입력 태그, 측정 값"""
    filters, _ = _options()
    tags = [profile["district"], f"만 {profile['age']}세"]
    if filters:
        if profile.get("income"):
            tags.append(filters["income"].get(profile["income"], ""))
        tags += [filters["codes"].get(c, c) for c in profile.get("codes") or []]
        qs = filters.get("questions", {})
        tags += [qs[k]["options"].get(v, v) for k, v in (profile.get("extra") or {}).items() if k in qs]
    groups = []
    for key, title, tone in VERDICTS:
        items = [i for i in data["items"] if i["verdict"] == key]
        if items:
            groups.append({"key": key, "title": title, "tone": tone, "items": items})
    counts = data["counts"]
    return {
        "data": data, "view": view, "tags": tags, "groups": groups,
        "running": data["status"] == "running",
        "progress": round(100 * data["judged"] / data["searched"]) if data["searched"] else 100,
        "count_yes": counts["해당"], "count_maybe": counts["아마 해당"],
        "count_check": counts["확인 필요"], "count_no": counts["해당 안 됨"],
    }


def results(request):
    """POST: 입력한 상황을 세션(쿠키)에 저장하고 GET 으로 넘긴다.
    GET: api 에 판단을 시작시키고(같은 상황이면 같은 작업) 지금까지 결과로 화면을 그린다 (?view=list|map)."""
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

    profile = _profile(request)
    if not profile:
        return redirect("index")
    view = "map" if request.GET.get("view") == "map" else "list"
    base_job = request.session.pop("base_job", None)   # 추가 질문에 답한 직후 한 번만
    data, err = api.call("POST", "/results", json={**profile, "base_job": base_job})
    ctx = {"error": err or (data and data["error"]), "kakao_js_key": settings.KAKAO_JS_KEY}
    if data:
        ctx.update(_body(data, profile, view))
    return render(request, "results.html", ctx)


def results_refine(request):
    """추가 질문의 답을 세션 상황에 더하고, 이전 작업(job)을 base 로 다시 판단하러 /results 로 보낸다.
    소득은 profile.income 에, 나머지는 profile.extra 에. '모름'(빈 값)은 넣지 않는다"""
    profile = _profile(request)
    if request.method != "POST" or not profile:
        return redirect("results")
    extra = dict(profile.get("extra") or {})
    for k, v in request.POST.items():
        if not k.startswith("q_") or not v:
            continue
        if k == "q_income":
            profile["income"] = v
        else:
            extra[k[2:]] = v
    profile["extra"] = extra
    request.session["profile"] = profile
    request.session["base_job"] = request.POST.get("job")
    return redirect("results")


def results_part(request):
    """결과 본문만 (화면이 1초마다 부른다). 작업이 사라졌으면 404 → 화면이 새로고침해 다시 시작"""
    profile = _profile(request)
    job = request.GET.get("job", "")
    if not profile or not job.isalnum():
        raise Http404
    view = "map" if request.GET.get("view") == "map" else "list"
    data, err = api.call("GET", f"/results/jobs/{job}")
    if err:
        return render(request, "_error.html", {"error": err})
    return render(request, "_results_body.html", {**_body(data, profile, view), "error": data["error"]})


def results_map(request):
    """지도 데이터(JSON): ?job= &lat= &lng= → api 가 내 주변 신청할 곳을 찾아 준다"""
    job = request.GET.get("job", "")
    if not _profile(request) or not job.isalnum():
        raise Http404
    params = {k: request.GET[k] for k in ("lat", "lng") if request.GET.get(k)}
    data, err = api.call("GET", f"/results/jobs/{job}/map", params=params, timeout=30)
    if err:
        return JsonResponse({"error": err}, status=502)
    return JsonResponse(data)


def detail(request, benefit_id):
    """지원금 하나의 상세 화면. ?job= 이 있으면 위에 판정 과정(원문 → 뽑은 조건 → 조건마다 판정 → 최종)도"""
    b, err = api.call("GET", f"/results/{benefit_id}")
    trace = trace_json = None
    job = request.GET.get("job")
    if job and b:
        trace, _ = api.call("GET", f"/results/jobs/{job}/{benefit_id}")
        if trace and trace.get("lines") is not None:
            trace_json = json.dumps(trace["lines"], ensure_ascii=False, indent=1)
    return render(request, "detail.html", {"b": b, "error": err, "trace": trace, "trace_json": trace_json})
