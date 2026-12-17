from django.contrib.auth.middleware import LoginRequiredMiddleware


class WebsiteLoginRequiredMiddleware(LoginRequiredMiddleware):
    exempt_path_prefixes = ("/admin/", "/api/", "/static/")

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.path_info.startswith(self.exempt_path_prefixes):
            return None
        return super().process_view(request, view_func, view_args, view_kwargs)
