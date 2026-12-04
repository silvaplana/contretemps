"""Module Essai (spec/modules/essai.md) : cours d'essai, page publique
d'inscription sans compte, QR codes, Admin > Essais."""

from .models import TrialInvitation, TrialSessionLine, TrialSettings, TrialSignature, TrialStudent, TrialTerms

__all__ = ["TrialInvitation", "TrialSessionLine", "TrialSettings", "TrialSignature", "TrialStudent", "TrialTerms"]
