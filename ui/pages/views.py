"""화면 연결만 한다: api 를 부르고 템플릿에 넘긴다.

/benefits  입력  →  /results  결과(목록 | 지도 탭)  →  /results/{id}  상세
결과는 api 가 작업을 만들 때 판정을 끝내고 돌려준다.
결과에는 '해당'만 온다 (api jobs.view). 입력하지 않은 정보는 거르지 않으므로, 목록은 모르는 정보별 탭(?only=)과
소득 구간 필터(?inc=)로 나눠 본다. 탭 · 필터는 주소에 둔다.
"""
import json
from urllib.parse import urlencode
from django.core.cache import cache
from django.conf import settings
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from pages import api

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
    return render(request, "index.html", {"opts": filters, "error": err, "ages": range(0, 26)})


def _profile(request):
    """세션에 저장한 상황. 없거나 예전 모양(지역 코드 region · 받는 사람 targets 가 없음)이면 None"""
    p = request.session.get("profile")
    if not p or not p.get("region") or not p.get("targets"):
        return None
    return p


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _rows(q, kind: str, limit: int) -> list[dict]:
    """트리에서 사람마다 보낸 칸(child_0_age, child_0_work, child_0_codes …)을 사람 목록으로. 나이가 없는 줄은 뺀다"""
    out = []
    for i in range(limit):
        age = q.get(f"{kind}_{i}_age")
        if age is None or (age != "unborn" and _int(age) is None) or (kind == "parent" and age == "unborn"):
            continue
        row = {"age": None if age == "unborn" else _int(age), "work": q.get(f"{kind}_{i}_work") or "none",
               "codes": q.getlist(f"{kind}_{i}_codes")}
        if kind == "parent":
            row["together"] = bool(q.get(f"parent_{i}_together"))
        out.append(row)
    return out


def _from_form(q) -> dict:
    """입력 트리(POST) → api 의 profile. 닫힌 가지는 화면이 보내지 않는다"""
    targets = q.getlist("targets")[:1]   # 받는 사람은 하나
    me = None
    if "self" in targets and _int(q.get("me_age")) is not None:
        me = {"age": _int(q.get("me_age")), "sex": q.get("me_sex"), "work": q.get("me_work") or "none",
              "codes": q.getlist("me_codes")}
    return {"region": q.get("region"), "targets": targets, "me": me,
            "children": _rows(q, "child", 8) if "child" in targets else [],
            "parents": _rows(q, "parent", 4) if "parent" in targets else [],
            "spouse": q.get("spouse") == "yes", "kids": q.get("kids") or "none", "pregnancy": q.get("pregnancy") or "none",
            "income": q.get("income") or None, "housing": q.get("housing") or None, "codes": q.getlist("codes")}


def _tags(data, profile, filters):
    """입력한 상황을 짧은 태그로: 지역 · 받는 사람 · 배우자 · 소득 · 집 · 해당 항목"""
    tags = [data.get("region", "")] + data.get("people", [])
    tags.append("배우자 있음" if profile.get("spouse") else "배우자 없음")
    if not filters:
        return tags
    for person in [profile.get("me") or {}] + profile.get("children", []) + profile.get("parents", []):   # 하는 일 · 해당하면
        if person.get("work") and person["work"] != "none":
            tags.append(filters["work"].get(person["work"], person["work"]))
        tags += [filters["self_codes"].get(c, c) for c in person.get("codes") or []]
    if profile.get("pregnancy") and profile["pregnancy"] != "none":
        tags.append(filters["pregnancy"].get(profile["pregnancy"], ""))
    if profile.get("income"):
        tags.append(filters["income"].get(profile["income"], ""))
    if profile.get("housing"):
        tags.append(filters["housing"].get(profile["housing"], ""))
    tags += [filters["house_codes"].get(c, c) for c in profile.get("codes") or []]
    return list(dict.fromkeys(tags))


def _filters(data, q, filters, unsure):
    """모르는 정보별 탭(only)과 소득 구간 필터(inc). 고른 것으로 거른 목록과 탭 · 필터 링크를 돌려준다.
    둘 다 소득을 '잘 모르겠어요'로 골랐을 때(unsure)만 보여 준다"""
    only, inc = (q.get("only", "all"), q.get("inc", "")) if unsure else ("all", "")
    labels = data.get("depend_labels", {})
    if only not in ("all", "clear") and only not in data.get("depends", {}):
        only = "all"
    income_labels = (filters or {}).get("income", {})
    if inc not in income_labels or "income" not in data.get("depends", {}):
        inc = ""

    def href(**kw):
        params = {"view": "list", "only": only, "inc": inc, **kw}
        return "?" + urlencode({k: v for k, v in params.items() if v and v not in ("all", "list")})

    items = [i for i in data["items"] if not inc or inc in i.get("income_fits", [])]
    tabs = [{"label": "전체", "count": len(items), "on": only == "all", "href": href(only="all")},
            {"label": "조건 다 맞음", "count": sum(1 for i in items if not i["depends"]), "on": only == "clear",
             "href": href(only="clear")}]
    tabs += [{"label": labels.get(k, k) + ("" if k == "other" else " 모름"), "count": sum(1 for i in items if k in i["depends"]), "on": only == k,
              "href": href(only=k)} for k in data.get("depends", {})]
    if only == "clear":
        items = [i for i in items if not i["depends"]]
    elif only != "all":
        items = [i for i in items if only in i["depends"]]
    if not unsure:
        tabs = tabs[:1]
    incomes = []
    if unsure and "income" in data.get("depends", {}):
        incomes = [{"label": "소득 전체", "on": not inc, "href": href(inc="")}]
        incomes += [{"label": v, "on": inc == k, "href": href(inc=k)} for k, v in income_labels.items()]
    for i in items:
        i["unknown"] = " · ".join(labels.get(d, d) for d in i["depends"] if not (d == "other" and i.get("other")))
    return items, tabs, incomes


def _body(data, profile, view, q):
    """결과 본문(_results_body.html)에 넘길 값: 탭 · 필터로 거른 목록의 받는 사람별 묶음, 입력 태그, 진행 · 측정 값"""
    filters, _ = _options()
    items, tabs, incomes = _filters(data, q, filters, unsure=not profile.get("income"))
    groups = []
    for person in data.get("people", []):
        mine = [i for i in items if i.get("person") == person]
        if mine:
            groups.append({"title": person, "items": mine})
    return {
        "data": data, "view": view, "tags": _tags(data, profile, filters), "groups": groups,
        "tabs": tabs, "incomes": incomes, "shown": len(items),
        "progress": round(100 * data["corrected"] / data["searched"]) if data["searched"] else 100,   # 보정표로 본 비율
    }


def results(request):
    """POST: 입력한 상황을 세션(쿠키)에 저장하고 GET 으로 넘긴다.
    GET: api 에 판정을 요청하고(같은 상황이면 같은 작업) 결과로 화면을 그린다 (?view=list|map)."""
    if request.method == "POST":
        request.session["profile"] = _from_form(request.POST)
        return redirect("results")

    profile = _profile(request)
    if not profile:
        return redirect("index")
    view = "map" if request.GET.get("view") == "map" else "list"
    data, err = api.call("POST", "/results", json=profile)
    ctx = {"error": err or (data and data["error"]), "kakao_js_key": settings.KAKAO_JS_KEY}
    if data:
        ctx.update(_body(data, profile, view, request.GET))
    return render(request, "results.html", ctx)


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
    """지원금 하나의 상세 화면. ?job= 이 있으면 위에 판정 과정(원문 → 보정표 조건 → 조건마다 판정 → 최종)도"""
    b, err = api.call("GET", f"/results/{benefit_id}")
    trace = trace_json = None
    job = request.GET.get("job")
    if job and b:
        trace, _ = api.call("GET", f"/results/jobs/{job}/{benefit_id}")
        if trace and trace.get("lines"):
            trace_json = json.dumps(trace["lines"], ensure_ascii=False, indent=1)
    return render(request, "detail.html", {"b": b, "error": err, "trace": trace, "trace_json": trace_json})


@require_GET
def home(request):
    return render(request, "home.html", {"kakao_js_key": settings.KAKAO_JS_KEY})


@require_GET
def go(request):
    return render(request, "go.html", {
        "hours": [(h, "오전" if h < 12 else "오후", h % 12 or 12) for h in range(24)],
        "minutes": range(0, 60, 5),
    })


@require_GET
def go_places(request):
    data, err = api.call("GET", "/places", params={"q": request.GET.get("q", "")})
    return JsonResponse(data) if not err else JsonResponse({"error": err}, status=502)


@require_POST
def go_route(request):
    try:
        coords = json.loads(request.body)
    except ValueError:
        return JsonResponse({"error": "출발지와 도착지 좌표를 확인해 주세요."}, status=400)
    data, err = api.call("POST", "/routes", json=coords)
    return JsonResponse(data) if not err else JsonResponse({"error": err}, status=502)


@require_POST
def go_parse(request):
    try:
        body = json.loads(request.body)
    except ValueError:
        return JsonResponse({"error": "읽을 일정을 적어 주세요."}, status=400)
    data, err = api.call("POST", "/schedules/parse", json=body, timeout=35)
    return JsonResponse(data) if not err else JsonResponse({"error": err}, status=502)
