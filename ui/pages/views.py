"""자주 가는 길 화면과 브라우저 요청을 FastAPI 에 연결한다."""
import json

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from pages import api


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
def go_walk(request):
    try:
        coords = json.loads(request.body)
    except ValueError:
        return JsonResponse({"error": "출발지와 도착지 좌표를 확인해 주세요."}, status=400)
    data, err = api.call("POST", "/routes/walk", json=coords)
    return JsonResponse(data) if not err else JsonResponse({"error": err}, status=502)


@require_POST
def go_parse(request):
    try:
        body = json.loads(request.body)
    except ValueError:
        return JsonResponse({"error": "읽을 일정을 적어 주세요."}, status=400)
    data, err = api.call("POST", "/schedules/parse", json=body, timeout=35)
    return JsonResponse(data) if not err else JsonResponse({"error": err}, status=502)


@require_POST
def go_arrivals(request):
    try:
        route = json.loads(request.body)
    except ValueError:
        return JsonResponse({"error": "지하철 경로를 확인해 주세요."}, status=400)
    data, err = api.call("POST", "/arrivals", json=route)
    return JsonResponse(data) if not err else JsonResponse({"error": err}, status=502)
