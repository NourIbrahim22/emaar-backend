from django.db import models
from django.contrib.gis.db import models
from apps.common.models import UUIDModel


class MaterialPrice(UUIDModel):
    material_name = models.CharField(max_length=50)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    snapshot_timestamp = models.DateTimeField(auto_now_add=True)
    engineering_coefficient = models.DecimalField(max_digits=6, decimal_places=3, default=1.0)
    unit = models.CharField(max_length=30, blank=True)
    stock = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    source = models.CharField(max_length=255, blank=True)
    effective_date = models.DateField(null=True, blank=True)
    previous_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)


class ExpertRule(UUIDModel):
    rule_description = models.CharField(max_length=200)
    logical_condition = models.JSONField()
    priority_weight_modifier = models.DecimalField(max_digits=5, decimal_places=2, default=1.0)
    is_active = models.BooleanField(default=True)


class PlanningScenario(UUIDModel):
    created_by = models.ForeignKey('accounts.User', on_delete=models.PROTECT)
    scenario_name = models.CharField(max_length=200)
    tested_weights = models.JSONField()
    status = models.CharField(max_length=30, default='draft')


class ReconstructionProject(UUIDModel):
    p_code = models.ForeignKey('geoassets.AdminBoundary', null=True, blank=True, on_delete=models.PROTECT)
    assigned_engineer = models.ForeignKey('accounts.User', null=True, blank=True,
                                         on_delete=models.PROTECT, related_name='priority_projects')
    status = models.CharField(max_length=30, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    project_name = models.CharField(max_length=300)
    allocated_budget = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    roi_score = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    ai_priority_rationale = models.JSONField(null=True, blank=True)
    scenario = models.ForeignKey(PlanningScenario, null=True, on_delete=models.SET_NULL)


class ProjectBOQ(UUIDModel):
    project = models.ForeignKey(ReconstructionProject, on_delete=models.CASCADE, related_name='boq_items')
    material = models.ForeignKey(MaterialPrice, on_delete=models.PROTECT)
    calculated_quantity = models.DecimalField(max_digits=12, decimal_places=2)
    frozen_unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    total_item_cost = models.DecimalField(max_digits=14, decimal_places=2)


class ProjectAppliedRule(UUIDModel):
    project = models.ForeignKey(ReconstructionProject, on_delete=models.CASCADE)
    rule = models.ForeignKey(ExpertRule, on_delete=models.PROTECT)


class FundingAllocation(UUIDModel):
    project = models.ForeignKey(ReconstructionProject, on_delete=models.CASCADE, related_name='funding')
    donor_user = models.ForeignKey('accounts.User', on_delete=models.PROTECT)
    allocated_amount = models.DecimalField(max_digits=14, decimal_places=2)
    allocation_date = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=30, default='pending')


class Report(UUIDModel):
    project = models.ForeignKey(ReconstructionProject, on_delete=models.CASCADE)
    generated_by = models.ForeignKey('accounts.User', on_delete=models.PROTECT)
    report_type = models.CharField(max_length=50)
    file_format = models.CharField(max_length=10)
    minio_file_path = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)


class ExchangeRateHistory(UUIDModel):
    currency_pair = models.CharField(max_length=20)
    conversion_rate = models.DecimalField(max_digits=12, decimal_places=4)
    recorded_at = models.DateTimeField(auto_now_add=True)
