from django.db import models


class ServiceLine(models.TextChoices):
    PRODUCT = "product", "Product Support"
    IT_GENERAL = "it_general", "IT / General Support"
