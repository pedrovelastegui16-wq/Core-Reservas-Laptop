from django import forms
from django.contrib.admin.helpers import ActionForm
from django.forms.models import BaseInlineFormSet
from .models import CondicionRegla
from .reglas_config import METRICAS, METRICAS_ADMIN, validar_minimos_preferencias
from complejos.models import Cancha, Complejo
import json


class CancelacionActionForm(ActionForm):
    motivo = forms.CharField(
        required=False,
        max_length=500,
        label="Motivo de cancelación",
        widget=forms.TextInput(attrs={"size": 40}),
    )


class CondicionReglaForm(forms.ModelForm):
    class Media:
        js = ("reservas/js/condiciones_regla.js",)

    class Meta:
        model = CondicionRegla
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        opciones = list(METRICAS_ADMIN)
        anterior = self.instance.metrica if self.instance.pk else None
        if anterior in METRICAS and anterior not in dict(opciones):
            opciones.append((anterior, METRICAS[anterior][0] + " (condición existente)"))
        self.fields["metrica"].choices = [("", "Selecciona qué quieres evaluar")] + opciones
        self.fields["metrica"].label = "Dato del usuario"
        self.fields["metrica"].help_text = "Se usa el período de días configurado arriba."
        preferencias = {
            "deporte_favorito": list(Cancha.DEPORTES),
            "complejo_favorito": [(str(c.pk), f"{c.nombre} — {c.ciudad}") for c in Complejo.objects.order_by("nombre", "pk")],
        }
        self.fields["metrica"].widget.attrs["data-preferencias"] = json.dumps(preferencias)
        self.fields["operador"].label = "Comparación"
        self.fields["operador"].choices = [
            ("", "Selecciona una comparación"), ("EQ", "Exactamente (=)"),
            ("GTE", "Como mínimo (≥)"), ("LTE", "Como máximo (≤)"),
        ]
        metrica = (self.data.get(self.add_prefix("metrica")) if self.is_bound else self.instance.metrica) or ""
        if metrica in METRICAS:
            _, tipo, minimo, maximo, _ = METRICAS[metrica]
            if metrica in preferencias:
                self.fields["valor"] = forms.ChoiceField(choices=[("", "Selecciona una opción")] + preferencias[metrica])
                self.fields["operador"].choices = [("EQ", "Exactamente (=)")]
            elif isinstance(tipo, tuple):
                self.fields["valor"] = forms.ChoiceField(choices=[(opcion, opcion) for opcion in tipo])
            else:
                self.fields["valor"] = forms.DecimalField(min_value=minimo, max_value=maximo,
                    decimal_places=0 if tipo == "entero" else 4)
        self.fields["valor"].label = "Valor esperado"
        if metrica in preferencias:
            ayuda = "Selecciona una opción y agrega otra condición con el mínimo de encuentros en esa preferencia."
        elif metrica.startswith("porcentaje_"):
            ayuda = "Escribe de 0 a 100 sin %. Ejemplo: 60. Combínalo con un mínimo de encuestas respondidas."
        elif metrica in ("calificacion_promedio", "ultima_calificacion"):
            ayuda = "Nota de 1 a 5. Usa punto para decimales: 4.5."
        elif metrica in METRICAS and METRICAS[metrica][1] == "entero":
            ayuda = "Número entero. Ejemplo: 3 para exigir al menos tres."
        else:
            ayuda = "Cantidades: 3. Notas: 4.5. Porcentajes: 60 (sin %)."
        self.fields["valor"].help_text = ayuda


class CondicionesReglaFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        condiciones = [f.cleaned_data for f in self.forms if f.cleaned_data and not f.cleaned_data.get("DELETE")]
        if self.instance.activa and not condiciones:
            raise forms.ValidationError("Una regla activa necesita al menos una condición.")
        validar_minimos_preferencias(condiciones)
