from rest_framework.permissions import BasePermission


class RolePermission(BasePermission):
    allowed_roles = []

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        role = getattr(request.user, 'role', None)
        return role is not None and role.role_name in self.allowed_roles


class CanApproveAssessment(RolePermission):
    allowed_roles = ['gov_employee']


class CanEditPrices(RolePermission):
    allowed_roles = ['engineer']


class CanViewTransparency(RolePermission):
    allowed_roles = ['donor', 'admin', 'gov_employee']


class IsAdminOrGov(RolePermission):
    allowed_roles = ['admin', 'gov_employee']