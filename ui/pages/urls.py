from django.urls import path

from . import views

# /benefits  지원금 입력
# └ /results          결과 (목록 | 지도 탭, ?view=map)
#    ├ /results/map    지도 데이터 JSON (?job= &lat= &lng=)
#    └ /results/{id}   상세
urlpatterns = [
    path("", views.home, name="home"),
    path("benefits", views.index, name="index"),
    path("go", views.go, name="go"),
    path("go/places", views.go_places, name="go_places"),
    path("go/parse", views.go_parse, name="go_parse"),
    path("go/route", views.go_route, name="go_route"),
    path("results", views.results, name="results"),
    path("results/map", views.results_map, name="results_map"),
    path("results/<str:benefit_id>", views.detail, name="detail"),
]
