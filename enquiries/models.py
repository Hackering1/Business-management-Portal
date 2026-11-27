from django.conf import settings
from django.db import models
from companies.models import CompanyOwnedModel
from clients.models import Client
class Enquiry(CompanyOwnedModel):
 class Status(models.TextChoices):
  NEW="NEW","New"; IN_PROGRESS="IN_PROGRESS","In progress"; QUOTED="QUOTED","Quoted"; WON="WON","Won"; LOST="LOST","Lost"
 class Priority(models.TextChoices):
  LOW="LOW","Low"; NORMAL="NORMAL","Normal"; HIGH="HIGH","High"; URGENT="URGENT","Urgent"
 enquiry_number=models.CharField(max_length=32); title=models.CharField(max_length=220); client=models.ForeignKey(Client,on_delete=models.PROTECT,related_name="enquiries"); description=models.TextField(blank=True); source=models.CharField(max_length=100,blank=True); status=models.CharField(max_length=16,choices=Status.choices,default=Status.NEW); priority=models.CharField(max_length=10,choices=Priority.choices,default=Priority.NORMAL); expected_value=models.DecimalField(max_digits=14,decimal_places=2,null=True,blank=True); expected_close_date=models.DateField(null=True,blank=True); assigned_to=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,blank=True,related_name="assigned_enquiries"); created_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="created_enquiries")
 class Meta:
  ordering=["-created_at"]; constraints=[models.UniqueConstraint(fields=["company","enquiry_number"],name="unique_enquiry_number_per_company")]; indexes=[models.Index(fields=["company","status","created_at"])]
 def __str__(self): return f"{self.enquiry_number} — {self.title}"


def visible_enquiries(company, staff_user=None):
    enquiries = Enquiry.objects.filter(company=company, client__company=company)
    if staff_user is not None:
        enquiries = enquiries.filter(models.Q(created_by=staff_user) | models.Q(assigned_to=staff_user))
    return enquiries
