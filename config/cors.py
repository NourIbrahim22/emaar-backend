from django.http import HttpResponse
from django.utils.cache import patch_vary_headers


class LocalFrontend:
    origins = {f'http://{host}:{port}' for host in ('localhost', '127.0.0.1')
               for port in (5173, 5174, 4173)}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = request.headers.get('Origin')
        if not request.path.startswith('/api/') or origin not in self.origins:
            return self.get_response(request)
        response = HttpResponse(status=204) if request.method == 'OPTIONS' else self.get_response(request)
        response['Access-Control-Allow-Origin'] = origin
        response['Access-Control-Allow-Headers'] = 'Authorization, Content-Type'
        if request.path == '/api/accounts/register/':
            response['Access-Control-Allow-Headers'] += ', X-CSRFToken'
            response['Access-Control-Allow-Credentials'] = 'true'
        response['Access-Control-Allow-Methods'] = 'GET, POST, PATCH, PUT, DELETE, OPTIONS'
        patch_vary_headers(response, ('Origin',))
        return response
