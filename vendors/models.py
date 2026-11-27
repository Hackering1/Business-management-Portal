from django.db import models
from companies.models import CompanyOwnedModel
class Vendor(CompanyOwnedModel):
    name=models.CharField(max_length=200); contact_person=models.CharField(max_length=160,blank=True); email=models.EmailField(blank=True); phone=models.CharField(max_length=30,blank=True); gstin=models.CharField(max_length=15,blank=True); address=models.TextField(blank=True); payment_terms=models.CharField(max_length=120,blank=True); notes=models.TextField(blank=True); is_active=models.BooleanField(default=True)
    class Meta:
        ordering=["name"]; indexes=[models.Index(fields=["company","name"])]; constraints=[models.UniqueConstraint(fields=["company","gstin"],condition=~models.Q(gstin=""),name="unique_vendor_gstin_per_company")]
    def __str__(self): return self.name
