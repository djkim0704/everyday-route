from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("go", views.go, name="go"),
    path("go/places", views.go_places, name="go_places"),
    path("go/parse", views.go_parse, name="go_parse"),
    path("go/arrivals", views.go_arrivals, name="go_arrivals"),
    path("go/route", views.go_route, name="go_route"),
    path("go/walk", views.go_walk, name="go_walk"),
]
