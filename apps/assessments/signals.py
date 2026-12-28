from django.db.models import F, Q, Sum
from django.db.models.signals import pre_save, post_save
from django.dispatch import receiver
from django.utils import timezone

from apps.accounts.models import User
from apps.costs.models import PlanningScenario, ProjectBOQ, ReconstructionProject
from .models import ProcessingJob, FieldTask, SmartNotification


def notify(kind, message, recipients):
    ids = User.objects.filter(recipients, is_active=True).values_list('pk', flat=True).distinct()
    SmartNotification.objects.bulk_create([
        SmartNotification(recipient_id=pk, notification_type=kind, message_content=message)
        for pk in ids
    ])


GOV = Q(role__role_name='gov_employee')


@receiver(pre_save, sender=ProcessingJob)
@receiver(pre_save, sender=PlanningScenario)
@receiver(pre_save, sender=FieldTask)
def remember_status(sender, instance, raw, update_fields, **kwargs):
    if raw or (update_fields and 'status' not in update_fields):
        return
    instance._previous_status = sender.objects.filter(pk=instance.pk).values_list(
        'status', flat=True
    ).first()
    if sender is FieldTask and instance.status != instance._previous_status:
        instance.completed_at = timezone.now() if instance.status == 'completed' else None


@receiver(post_save, sender=ProcessingJob)
@receiver(post_save, sender=PlanningScenario)
@receiver(post_save, sender=FieldTask)
def status_changed(sender, instance, created, raw, update_fields, **kwargs):
    if raw or (update_fields and 'status' not in update_fields):
        return
    if not created and instance.status == instance._previous_status:
        return
    if sender is ProcessingJob and instance.status == 'completed':
        notify('processing_completed', f'اكتملت المعالجة {instance.pk}', Q(pk=instance.initiated_by_id))
    elif sender is PlanningScenario and instance.status == 'approved':
        notify('plan_approved', f'تم اعتماد الخطة {instance.scenario_name}', GOV)
    elif sender is FieldTask:
        recipients = Q(pk=instance.assigned_user_id) if instance.assigned_user_id else Q(role__role_name='field_team')
        if created:
            notify('field_task_assigned', f'تم تعيين مهمة ميدانية جديدة لك: {instance.pk}', recipients)
        elif instance.status == 'pending' and update_fields and 'rejected_reports' in update_fields:
            notify('field_recheck_requested', f'طلب المهندس إعادة التحقق للمهمة {instance.pk} · {instance.recheck_reason}',
                   Q(pk=instance.assigned_user_id))
        else:
            notify('field_task_updated', f'تحديث المهمة {instance.pk}: {instance.status}', recipients)
            if instance.status == 'completed':
                owner = instance.created_by_id or instance.asset.reviewed_by_id
                if owner:
                    notify('field_task_completed', f'تقرير التحقق الميداني جاهز للأصل {instance.asset_id}',
                           Q(pk=owner))


# TODO(costs): replace the BOQ estimate once actual expense data is available.
def over_budget(project_id):
    return ReconstructionProject.objects.filter(pk=project_id).annotate(
        total=Sum('boq_items__total_item_cost')
    ).filter(total__gt=F('allocated_budget')).exists()


@receiver(pre_save, sender=ProjectBOQ)
@receiver(pre_save, sender=ReconstructionProject)
def remember_budget(sender, instance, raw, **kwargs):
    if not raw:
        instance._was_over = over_budget(instance.project_id if sender is ProjectBOQ else instance.pk)


@receiver(post_save, sender=ProjectBOQ)
@receiver(post_save, sender=ReconstructionProject)
def check_budget(sender, instance, raw, **kwargs):
    if raw or instance._was_over:
        return
    pk = instance.project_id if sender is ProjectBOQ else instance.pk
    if over_budget(pk):
        donors = Q(role__role_name='donor', fundingallocation__project_id=pk)
        notify('budget_exceeded', f'تجاوزت التكلفة التقديرية ميزانية المشروع {pk}', GOV | donors)
