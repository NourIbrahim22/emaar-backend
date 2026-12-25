from rest_framework.permissions import BasePermission


class RolePermission(BasePermission):
    """صلاحية أساسية تتحقق من دور المستخدم."""
    allowed_roles = []

    def has_permission(self, request, view):
        return (
            request.user.is_authenticated
            and request.user.role
            and request.user.role.role_name in self.allowed_roles
        )


class CanReadGeoassets(RolePermission):
    """القراءة متاحة لجميع الأدوار المسجلة."""
    allowed_roles = ['admin', 'gov_employee', 'engineer', 'donor', 'field_team']


class CanWriteGeoassets(RolePermission):
    """الكتابة (رفع صور، استيراد OSM، إنشاء أصول) للمهندس والإدارة."""
    allowed_roles = ['engineer', 'gov_employee']


class CanImportOSM(RolePermission):
    """استيراد OSM للمهندس فقط."""
    allowed_roles = ['engineer']


class CanUploadSatellite(RolePermission):
    """رفع صور الأقمار الصناعية للمهندس فقط."""
    allowed_roles = ['engineer']