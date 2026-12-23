from django import forms

class ProjectForm(forms.Form):
    name = forms.CharField(max_length=120, strip=True)
    description = forms.CharField(required=False, widget=forms.Textarea)

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise forms.ValidationError("Project name is required.")
        return name

class GoldenReferenceForm(forms.Form):
    project_id = forms.UUIDField()
    device_name = forms.CharField(max_length=120, strip=True)
    admin_name = forms.CharField(max_length=120, strip=True)
    description = forms.CharField(required=False, widget=forms.Textarea)
    image = forms.FileField(required=False)
    crop = forms.CharField(max_length=128)
    generation_key = forms.UUIDField()
    supersedes_reference_id = forms.UUIDField(required=False)

    def clean_device_name(self):
        value = self.cleaned_data["device_name"].strip()
        if not value:
            raise forms.ValidationError("Device Name is required.")
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise forms.ValidationError("Device Name cannot contain control characters.")
        return value

    def clean_admin_name(self):
        value = self.cleaned_data["admin_name"].strip()
        if not value:
            raise forms.ValidationError("Admin Name is required.")
        return value

class InspectionForm(forms.Form):
    project_id = forms.UUIDField()
    panel_id = forms.CharField(max_length=120, strip=True)
    golden_reference_id = forms.UUIDField()
    associate_name = forms.CharField(max_length=120, strip=True)
    image = forms.FileField(required=False)
    crop = forms.CharField(max_length=128)
    generation_key = forms.UUIDField()

    def clean_panel_id(self):
        value = self.cleaned_data["panel_id"].strip()
        if not value:
            raise forms.ValidationError("Panel ID is required.")
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise forms.ValidationError("Panel ID cannot contain control characters.")
        return value

    def clean_associate_name(self):
        value = self.cleaned_data["associate_name"].strip()
        if not value:
            raise forms.ValidationError("Associate Name is required.")
        return value
from django import forms


class ReferenceGroupForm(forms.Form):
    project_id = forms.UUIDField()
    panel_id = forms.CharField(max_length=120, strip=True)
    vertical_id = forms.CharField(max_length=120, strip=True)
    admin_name = forms.CharField(max_length=120, strip=True)
    description = forms.CharField(required=False)
    request_key = forms.UUIDField()


class ReferenceDeviceForm(forms.Form):
    device_name = forms.CharField(max_length=120, strip=True)
    image = forms.FileField()
    crop = forms.JSONField()
    request_key = forms.UUIDField()
    replace_id = forms.UUIDField(required=False)
