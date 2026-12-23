from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from uuid import uuid4


def assign_role(user, role):
    group, _ = Group.objects.get_or_create(name=role)
    user.groups.set([group])
    return user


def login_admin(client):
    user = get_user_model().objects.create_user(username="test-admin-" + uuid4().hex)
    assign_role(user, "ADMIN")
    client.force_login(user)
    return user

def admin_client():
    from django.test import Client
    client = Client()
    client._panelsight_user = login_admin(client)
    return client
