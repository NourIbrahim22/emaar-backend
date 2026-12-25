from django.urls import path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from .serializers import LoginSerializer
from .views import Logout, TwoFactor, PasswordReset, ConfirmReset, RegisterView, MeView, RoleListView, UserListView

urlpatterns = [
    path('me/2fa/', TwoFactor.as_view()),
    path('password-reset/', PasswordReset.as_view()),
    path('password-reset/confirm/', ConfirmReset.as_view()),
    path('logout/', Logout.as_view()),
    path('register/', RegisterView.as_view(), name='register'),
    path('login/', TokenObtainPairView.as_view(serializer_class=LoginSerializer), name='token_obtain_pair'),
    path('refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('me/', MeView.as_view(), name='me'),
    path('roles/', RoleListView.as_view(), name='roles'),
    path('users/', UserListView.as_view(), name='users'),
]