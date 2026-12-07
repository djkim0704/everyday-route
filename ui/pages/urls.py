from django.urls import path

from . import views

# /  입력
# └ /results          결과 (목록 | 지도 탭, ?view=map)
#    ├ /results/part   결과 본문만 (판단 중에 1초마다, ?job=)
#    └ /results/{id}   상세
urlpatterns = [
    path("", views.index, name="index"),
    path("results", views.results, name="results"),
    path("results/part", views.results_part, name="results_part"),
    path("results/<str:benefit_id>", views.detail, name="detail"),
]
