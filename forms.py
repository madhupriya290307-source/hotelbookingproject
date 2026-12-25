from django import forms


class AvailabilityForm(forms.Form):

    check_in = forms.DateField(
        widget=forms.DateInput(
            attrs={
                'type': 'date',
                'class': 'availability-input'
            }
        )
    )

    check_out = forms.DateField(
        widget=forms.DateInput(
            attrs={
                'type': 'date',
                'class': 'availability-input'
            }
        )
    )

    guests = forms.IntegerField(
        min_value=1,
        max_value=10,
        initial=2,
        widget=forms.NumberInput(
            attrs={
                'class': 'availability-input',
                'min': '1',
                'max': '10'
            }
        )
    )

    def clean(self):
        cleaned_data = super().clean()

        check_in = cleaned_data.get('check_in')
        check_out = cleaned_data.get('check_out')

        if check_in and check_out:

            if check_out <= check_in:
                raise forms.ValidationError(
                    "Check-out date must be after check-in date."
                )

        return cleaned_data