from django.contrib.auth import views as auth_views
from django.urls import path

from .views import dashboard_home, documents_home


app_name = "dashboard"
urlpatterns = [
    path("", dashboard_home, name="home"),
    path("documents/", documents_home, name="documents"),
    path(
        "login/",
        auth_views.LoginView.as_view(
            template_name="dashboard/login.html",
            redirect_authenticated_user=True,
            next_page="/",
        ),
        name="login",
    ),
    path(
        "logout/",
        auth_views.LogoutView.as_view(next_page="/"),
        name="logout",
    ),
]
