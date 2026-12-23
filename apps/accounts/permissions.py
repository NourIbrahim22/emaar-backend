from rest_framework.permissions import BasePermission


class RolePermission(BasePermission):
    allowed_roles = []

    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role in self.allowed_roles


class CanApproveAssessment(RolePermission):
    allowed_roles = ['gov_employee']


class CanEditPrices(RolePermission):
    allowed_roles = ['engineer']


class CanViewTransparency(RolePermission):
    allowed_roles = ['donor', 'admin', 'gov_employee']


class IsAdminOrGov(RolePermission):
    allowed_roles = ['admin', 'gov_employee']