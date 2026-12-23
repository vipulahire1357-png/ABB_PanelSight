"""Provision one application account from a terminal."""
import getpass
import warnings

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from webapp.access import ROLES


class Command(BaseCommand):
    help = "Interactively create an ADMIN or INSPECTOR account."

    def handle(self, *args, **options):
        try:
            username = input("Username: ").strip()
            role = input("Role (ADMIN or INSPECTOR): ").strip().upper()
        except (EOFError, KeyboardInterrupt):
            raise CommandError("Account creation cancelled.") from None
        if not username:
            raise CommandError("Username is required.")
        if role not in ROLES:
            raise CommandError("Role must be ADMIN or INSPECTOR.")
        user_model = get_user_model()
        if user_model.objects.filter(username__iexact=username).exists():
            raise CommandError("That username already exists.")
        user = user_model(username=username)
        try:
            user_model._meta.get_field("username").clean(username, user)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from None
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("Password (at least 14 characters): ")
                confirmation = getpass.getpass("Confirm password: ")
        except getpass.GetPassWarning:
            raise CommandError("A terminal with hidden password input is required.") from None
        except (EOFError, KeyboardInterrupt):
            raise CommandError("Account creation cancelled.") from None
        if not password or len(password) < 14:
            raise CommandError("Password must contain at least 14 characters.")
        if password != confirmation:
            raise CommandError("Passwords do not match.")
        try:
            validate_password(password, user)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from None
        try:
            with transaction.atomic():
                if user_model.objects.filter(username__iexact=username).exists():
                    raise CommandError("That username already exists.")
                user.set_password(password)
                user.save()
                group, _ = Group.objects.get_or_create(name=role)
                user.groups.set([group])
        except IntegrityError:
            raise CommandError("Account could not be created. Check the username and try again.") from None
        self.stdout.write(self.style.SUCCESS(f"Created {role} account: {username}"))
