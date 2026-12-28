from apps.geoassets.permissions import RolePermission


class IsFieldTeam(RolePermission):
    allowed_roles = ('field_team',)


class IsGovernmentEmployee(RolePermission):
    allowed_roles = ('gov_employee',)


class CanSubmitPlan(IsGovernmentEmployee):
    pass


class IsEngineer(RolePermission):
    allowed_roles = ('engineer',)


class IsEngineerOrGov(RolePermission):
    allowed_roles = ('engineer', 'gov_employee', 'admin')


class IsGovEmployee(RolePermission):
    allowed_roles = ('gov_employee', 'admin')


class CanReviewAssessment(RolePermission):
    allowed_roles = ('engineer', 'gov_employee')


class CanApproveAssessment(CanReviewAssessment):
    pass


class CanRequestRevision(CanReviewAssessment):
    pass


class CanSendToField(CanReviewAssessment):
    pass


class CanExportAssessment(CanReviewAssessment):
    pass
