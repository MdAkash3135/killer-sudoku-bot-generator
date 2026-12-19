import secrets

from django import forms
from django.conf import settings

from .models import Book, Level


class BookForm(forms.ModelForm):
    level = forms.ChoiceField(choices=Level.choices, initial=Level.MEDIUM, widget=forms.RadioSelect)
    quantity = forms.IntegerField(min_value=1, max_value=settings.BOOK_MAX_QUANTITY, initial=50)
    base_seed = forms.IntegerField(
        required=False,
        min_value=0,
        max_value=2**53,
        label="Seed (optional)",
        help_text="Same level + seed always gives the same book. Leave empty for a random one.",
    )

    class Meta:
        model = Book
        fields = ["title", "level", "quantity", "base_seed"]
        widgets = {"title": forms.TextInput(attrs={"placeholder": "e.g. Killer Sudoku Vol. 1"})}
        labels = {"title": "Book title (optional)"}

    def clean_base_seed(self):
        seed = self.cleaned_data.get("base_seed")
        return secrets.randbelow(10**9) if seed is None else seed
