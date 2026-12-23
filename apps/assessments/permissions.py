from rest_framework.permissions import BasePermission


class IsFieldTeam(BasePermission):
    def has_permission(self, request, view):
        return (
            request.user.is_authenticated
            and request.user.role
            and request.user.role.role_name == 'field_team'
        )


class IsEngineerOrGov(BasePermission):
    def has_permission(self, request, view):
        return (
            request.user.is_authenticated
            and request.user.role
            and request.user.role.role_name in ('engineer', 'gov_employee')
        )


class IsGovEmployee(BasePermission):
    def has_permission(self, request, view):
        return (
            request.user.is_authenticated
            and request.user.role
            and request.user.role.role_name == 'gov_employee'
        )