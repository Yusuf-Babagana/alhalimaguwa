from django.db import models


class Method(models.TextChoices):
    """How money changed hands. Cash goes in the cash column of the books; the rest go through the bank."""

    CASH = "cash", "Cash"
    BANK = "bank_transfer", "Bank transfer"
    POS = "pos", "POS / card"
    CHEQUE = "cheque", "Cheque"
