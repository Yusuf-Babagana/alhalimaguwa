from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.db import models

from core.models import TimeStampedModel

from .permissions import ALL_PERMISSIONS, ROLE_CHOICES


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create(self, email, password, **extra):
        if not email:
            raise ValueError("An email address is required.")
        user = self.model(email=email.strip().lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.update(is_staff=True, is_superuser=True)
        return self._create(email, password, **extra)

    def get_by_natural_key(self, email):
        return self.get(email=(email or "").strip().lower())


class User(AbstractUser):
    """Staff sign in with their email address."""

    username = None
    email = models.EmailField("email address", unique=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["first_name"]
    objects = UserManager()

    def __str__(self):
        return self.display_name

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        return self.get_full_name() or self.email

    def can(self, permission):
        """Dashboard permission check used by every staff view and template."""
        if not (self.is_active and self.is_staff):
            return False
        if self.is_superuser:
            return True
        profile = getattr(self, "staff_profile", None)
        return bool(profile and permission in profile.permissions)

    @property
    def granted(self):
        if self.is_active and self.is_superuser:
            return set(ALL_PERMISSIONS)
        profile = getattr(self, "staff_profile", None)
        return set(profile.permissions) if profile and self.is_active and self.is_staff else set()


class StaffProfile(TimeStampedModel):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="staff_profile")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    phone = models.CharField(max_length=30, blank=True)
    permissions = models.JSONField(default=list, blank=True)

    def __str__(self):
        return f"{self.user} ({self.get_role_display()})"
