from io import BytesIO

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.forms import SetPasswordForm
from django.core.files.base import ContentFile
from .models import Company, Membership, CompanyDocumentSettings
from .constants import INDIAN_STATE_CHOICES, is_valid_gstin

class CompanyCreateForm(forms.ModelForm):
    admin_email = forms.EmailField()
    admin_full_name = forms.CharField(max_length=160)
    admin_password = forms.CharField(label="Administrator password", required=False, strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}), help_text="Leave both password fields blank to send a setup email instead. Existing accounts retain their password.")
    admin_password_confirm = forms.CharField(label="Confirm administrator password", required=False, strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean(self):
        data = super().clean()
        password = data.get("admin_password") or ""
        confirmation = data.get("admin_password_confirm") or ""
        if password != confirmation:
            self.add_error("admin_password_confirm", "Passwords must match.")
        elif password:
            User = get_user_model()
            email = data.get("admin_email") or ""
            if User.objects.filter(email__iexact=email).exists():
                self.add_error("admin_password", "This account already exists. Leave passwords blank to link it without changing its credentials.")
            else:
                try:
                    validate_password(password, User(email=email, full_name=data.get("admin_full_name", "")))
                except forms.ValidationError as exc:
                    self.add_error("admin_password", exc)
        return data

    state_code = forms.ChoiceField(choices=[("", "Select company state")] + INDIAN_STATE_CHOICES, required=False)
    class Meta:
        model = Company
        fields = ["name", "legal_name", "email", "phone", "gstin", "state_code", "address"]

    def clean_gstin(self):
        value = (self.cleaned_data.get("gstin") or "").strip().upper()
        if value and not is_valid_gstin(value):
            raise forms.ValidationError("Enter a valid 15-character GSTIN.")
        state_code = self.data.get("state_code") or self.initial.get("state_code") or ""
        if value and state_code and value[:2] != state_code:
            raise forms.ValidationError("The GSTIN state code must match the company state.")
        return value

class CompanySelectForm(forms.Form):
    membership = forms.ModelChoiceField(queryset=Membership.objects.none(), widget=forms.Select(attrs={"class":"form-select"}))
    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user:
            self.fields["membership"].queryset = Membership.objects.filter(
                user=user, is_active=True, company__status=Company.Status.ACTIVE,
                role__in=Membership.Role.values,
            ).select_related("company").order_by("company__name", "pk")
            self.fields["membership"].label_from_instance = lambda m: f"{m.company.name} — {m.get_role_display()}"


class CompanyLogoInput(forms.ClearableFileInput):
    template_name = "companies/logo_input.html"

    def is_initial(self, value):
        return bool(value and value.storage.exists(value.name))


class CompanyProfileForm(forms.ModelForm):
    class Meta:
        model = Company
        fields = ["name", "legal_name", "email", "phone", "gstin", "state_code", "address", "logo"]
        widgets = {"address": forms.Textarea(attrs={"rows": 3}), "logo": CompanyLogoInput}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-control")

    def clean_gstin(self):
        value = (self.cleaned_data.get("gstin") or "").strip().upper()
        previous = (self.instance.gstin or "").strip().upper() if self.instance.pk else ""
        if value and value != previous and not is_valid_gstin(value):
            raise forms.ValidationError("Enter a valid 15-character GSTIN.")
        return value

    def clean(self):
        cleaned = super().clean()
        gstin, state_code = cleaned.get("gstin"), cleaned.get("state_code")
        previous_gstin = (self.instance.gstin or "").strip().upper() if self.instance.pk else ""
        previous_state = self.instance.state_code if self.instance.pk else ""
        if gstin and state_code and gstin[:2] != state_code and (gstin != previous_gstin or state_code != previous_state):
            self.add_error("gstin", "The GSTIN state code must match the company state.")
        return cleaned

    def clean_logo(self):
        logo = self.cleaned_data.get("logo")
        from django.core.files.uploadedfile import UploadedFile
        if not isinstance(logo, UploadedFile):
            return logo
        if logo.size > 5 * 1024 * 1024:
            raise forms.ValidationError("Company logo must be 5 MB or smaller.")
        try:
            from PIL import Image, ImageOps
            logo.seek(0)
            with Image.open(logo) as image:
                if image.width > 5000 or image.height > 5000:
                    raise forms.ValidationError("Company logo dimensions must not exceed 5000 × 5000 pixels.")
                oriented = ImageOps.exif_transpose(image)
                normalized = oriented.convert("RGBA")
                buffer = BytesIO()
                normalized.save(buffer, format="PNG")
                if buffer.tell() > 5 * 1024 * 1024:
                    raise forms.ValidationError("The normalized company logo must be 5 MB or smaller.")
        except forms.ValidationError:
            raise
        except Exception as exc:
            raise forms.ValidationError("Upload a valid image file for the company logo.") from exc
        return ContentFile(buffer.getvalue(), name="company-logo.png")


class CompanyDocumentSettingsForm(forms.ModelForm):
    remove_quotation_watermark = forms.BooleanField(required=False)
    remove_quotation_signature = forms.BooleanField(required=False)
    remove_quotation_seal = forms.BooleanField(required=False)

    def clean(self):
        data = super().clean()
        for field in ("quotation_signature", "quotation_seal", "quotation_watermark"):
            if data.get("remove_" + field):
                data[field] = False
        return data

    class Meta:
        model = CompanyDocumentSettings
        fields = [
            "quotation_prefix", "purchase_order_prefix", "invoice_prefix", "number_padding",
            "template_style", "accent_color", "show_logo", "show_hsn_sac", "show_gst_breakdown",
            "quotation_default_terms", "purchase_order_default_terms", "invoice_default_terms",
            "bank_name", "bank_account_name", "bank_account_number", "bank_ifsc", "bank_branch", "footer_text",
            "quotation_website", "quotation_cin", "quotation_signatory", "quotation_designation", "quotation_place", "quotation_watermark", "quotation_signature", "quotation_seal",
        ]
        widgets = {
            "quotation_default_terms": forms.Textarea(attrs={"rows": 3}),
            "purchase_order_default_terms": forms.Textarea(attrs={"rows": 3}),
            "invoice_default_terms": forms.Textarea(attrs={"rows": 3}),
            "footer_text": forms.Textarea(attrs={"rows": 2}),
            "accent_color": forms.TextInput(attrs={"type": "color"}),
            "quotation_watermark": forms.FileInput(),
            "quotation_signature": forms.FileInput(),
            "quotation_seal": forms.FileInput(),
        }

    def clean_quotation_watermark(self):
        return self._clean_quote_image("quotation_watermark")

    def clean_quotation_signature(self):
        return self._clean_quote_image("quotation_signature")

    def clean_quotation_seal(self):
        return self._clean_quote_image("quotation_seal")

    def _clean_quote_image(self, field):
        from django.core.files.uploadedfile import UploadedFile
        value = self.cleaned_data.get(field)
        if not isinstance(value, UploadedFile):
            return value
        if value.size > 5 * 1024 * 1024:
            raise forms.ValidationError("Image must be 5 MB or smaller.")
        from PIL import Image
        try:
            value.seek(0)
            with Image.open(value) as img:
                if max(img.size) > 3000:
                    raise ValueError("Image dimensions exceed 3000 pixels")
                buf = BytesIO()
                img.convert("RGBA").save(buf, format="PNG")
                if buf.tell() > 5 * 1024 * 1024:
                    raise ValueError("Image too large")
            return ContentFile(buf.getvalue(), name=field + ".png")
        except Exception as exc:
            raise forms.ValidationError("Upload a valid image, maximum 3000 pixels and 5 MB.") from exc

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs.setdefault("class", "form-check-input")
            elif name != "accent_color":
                field.widget.attrs.setdefault("class", "form-control")
            else:
                field.widget.attrs.setdefault("class", "form-control form-control-color")
        for name in ("quotation_prefix", "purchase_order_prefix", "invoice_prefix"):
            self.fields[name].widget.attrs["maxlength"] = 12
            self.fields[name].help_text = "1–12 letters, numbers or hyphens. Existing document numbers are never rewritten."

class MembershipInviteForm(forms.Form):
    email = forms.EmailField()
    full_name = forms.CharField(max_length=160, required=False)
    role = forms.ChoiceField(choices=[(Membership.Role.MANAGER, "Manager"), (Membership.Role.STAFF, "Staff")])

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


class MembershipRoleForm(forms.Form):
    role = forms.ChoiceField(choices=Membership.Role.choices)


class CompanyAdminPasswordForm(SetPasswordForm):
    pass
