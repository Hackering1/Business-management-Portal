import uuid
from django.contrib import messages
from django.db import transaction
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404,redirect,render
from django.http import HttpResponse
from django.utils import timezone
from django.views.decorators.http import require_POST
from companies.decorators import company_required,roles_required
from companies.models import Membership
from documents.crud import visible_documents
from quotations.models import Quotation
from .forms import EnquiryForm
from .models import Enquiry, visible_enquiries

def _visible(request):
 staff_user = request.user if request.active_membership.role == Membership.Role.STAFF else None
 return visible_enquiries(request.active_company, staff_user).select_related("client", "assigned_to", "created_by")
@company_required
def enquiry_list(request):
 qs=_visible(request); query=request.GET.get("q","").strip(); status=request.GET.get("status",""); priority=request.GET.get("priority","")
 if query: qs=qs.filter(Q(enquiry_number__icontains=query)|Q(title__icontains=query)|Q(client__name__icontains=query)|Q(assigned_to__full_name__icontains=query))
 if status in Enquiry.Status.values: qs=qs.filter(status=status)
 if priority in Enquiry.Priority.values: qs=qs.filter(priority=priority)
 page=Paginator(qs.order_by("-created_at"),10).get_page(request.GET.get("page"))
 return render(request,"records/enquiry_list.html",{"page_obj":page,"query":query,"status_filter":status,"priority_filter":priority,"statuses":Enquiry.Status.choices,"priorities":Enquiry.Priority.choices})
@roles_required(Membership.Role.ADMIN,Membership.Role.MANAGER,Membership.Role.STAFF)
@transaction.atomic
def enquiry_create(request):
 form=EnquiryForm(request.POST or None,company=request.active_company)
 if request.method=="POST" and form.is_valid():
  obj=form.save(commit=False); obj.company=request.active_company; obj.created_by=request.user; obj.enquiry_number=f"ENQ-{timezone.localdate():%Y}-{uuid.uuid4().hex[:8].upper()}"; obj.save()
  from documents.services import record_audit
  record_audit(company=request.active_company, actor=request.user, event="ENQUIRY_CREATED", obj=obj, description=f"Enquiry created: {obj.enquiry_number}", request=request)
  messages.success(request,f"Enquiry {obj.enquiry_number} created successfully."); return redirect("enquiry_detail",pk=obj.pk)
 return render(request,"records/form.html",{"form":form,"record_type":"Enquiry","cancel_url":"enquiry_list"})
@company_required
def enquiry_detail(request,pk):
 obj=get_object_or_404(_visible(request),pk=pk); can_edit=request.active_membership.role!=Membership.Role.STAFF or obj.created_by_id==request.user.pk or obj.assigned_to_id==request.user.pk
 quotations = visible_documents(request, Quotation, "quotation").filter(enquiry=obj).order_by("-created_at", "-pk")
 return render(request, "records/enquiry_detail.html", {"object": obj, "can_edit": can_edit, "quotations": quotations[:8]})
@roles_required(Membership.Role.ADMIN,Membership.Role.MANAGER,Membership.Role.STAFF)
@transaction.atomic
def enquiry_edit(request,pk):
 obj=get_object_or_404(_visible(request),pk=pk)
 if request.active_membership.role==Membership.Role.STAFF and obj.created_by_id!=request.user.pk and obj.assigned_to_id!=request.user.pk:
  from django.http import HttpResponseForbidden
  return HttpResponseForbidden("You can only update enquiries you created or are assigned to.")
 form=EnquiryForm(request.POST or None,instance=obj,company=request.active_company)
 if request.method=="POST" and form.is_valid():
  form.save()
  from documents.services import record_audit
  record_audit(company=request.active_company, actor=request.user, event="ENQUIRY_UPDATED", obj=obj, description=f"Enquiry updated: {obj.enquiry_number}", request=request)
  messages.success(request,"Enquiry updated successfully."); return redirect("enquiry_detail",pk=obj.pk)
 return render(request,"records/form.html",{"form":form,"record_type":"Enquiry","cancel_url":"enquiry_detail","cancel_pk":obj.pk})
@roles_required(Membership.Role.ADMIN,Membership.Role.MANAGER)
@require_POST
@transaction.atomic
def enquiry_delete(request,pk):
 obj=get_object_or_404(Enquiry,pk=pk,company=request.active_company)
 obj.delete()
 from documents.services import record_audit
 record_audit(company=request.active_company, actor=request.user, event="ENQUIRY_DELETED", obj=obj, object_id=pk, description=f"Enquiry deleted: {obj.enquiry_number}", request=request)
 messages.success(request,"Enquiry deleted successfully."); return redirect("enquiry_list")


@company_required
@require_POST
def enquiry_download_pdf(request, pk):
    from django.contrib.contenttypes.models import ContentType
    from documents.models import DocumentAttachment
    from documents.pdf import build_enquiry_pdf
    from documents.services import cleanup_failed_pdf, record_history

    with cleanup_failed_pdf() as store, transaction.atomic():
        obj = get_object_or_404(_visible(request).select_for_update(of=("self",)), pk=pk)
        pdf_bytes = build_enquiry_pdf(obj)
        attachment = DocumentAttachment.objects.filter(
            company=obj.company, content_type=ContentType.objects.get_for_model(obj),
            object_id=obj.pk, document_type="ENQUIRY",
        ).first()
        unchanged = False
        if attachment:
            try:
                with attachment.file.open("rb") as pdf:
                    unchanged = pdf.read() == pdf_bytes
            except OSError:
                pass
        if not unchanged:
            store(obj, request.user, "ENQUIRY", pdf_bytes)
        record_history(obj, request.user, "PDF_GENERATED", f"Enquiry PDF generated for {obj.enquiry_number}")
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{obj.enquiry_number}.pdf"'
    return response
