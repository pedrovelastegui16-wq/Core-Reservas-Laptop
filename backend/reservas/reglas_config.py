"""Catálogo cerrado de métricas; nunca se ejecutan expresiones del administrador."""
from decimal import Decimal, InvalidOperation
from django.core.exceptions import ValidationError

MOTIVOS = ("PRECIO", "HORARIO", "UBICACION", "CAMBIO_PLANES", "INSTALACIONES", "OTRO")
SOLUCIONES = ("DESCUENTO", "CAMBIO_HORARIO", "OTRA_CANCHA", "MEJORES_INSTALACIONES", "NADA", "OTRO")
ASPECTOS = ("PRECIO", "INSTALACIONES", "ATENCION", "DISPONIBILIDAD", "NINGUNO", "OTRO")
# nombre: etiqueta, tipo, mínimo, máximo, fuente de evidencia
METRICAS = {
    "reservas_finalizadas": ("Reservas finalizadas", "entero", 0, None, "reservas"),
    "cancelaciones_recientes": ("Cancelaciones realizadas", "entero", 0, None, "historial"),
    "cancelaciones_respondidas": ("Encuestas de cancelación respondidas", "entero", 0, None, "cancelaciones"),
    "ultimo_motivo": ("Último motivo de cancelación", MOTIVOS, None, None, "ultima_cancelacion"),
    "ultima_solucion": ("Última solución de cancelación", SOLUCIONES, None, None, "ultima_cancelacion"),
    "experiencias_respondidas": ("Encuestas de experiencia respondidas", "entero", 0, None, "experiencias"),
    "calificacion_promedio": ("Calificación promedio", "numero", 1, 5, "experiencias"),
    "ultima_calificacion": ("Última calificación", "entero", 1, 5, "ultima_experiencia"),
    "ultimo_aspecto": ("Último aspecto por mejorar", ASPECTOS, None, None, "ultima_experiencia"),
    "deporte_favorito": ("Deporte más reservado", "deporte", None, None, "reservas"),
    "complejo_favorito": ("Complejo más reservado", "complejo", None, None, "reservas"),
    "reservas_deporte_favorito": ("Reservas en el deporte más reservado", "entero", 1, None, "reservas"),
    "reservas_complejo_favorito": ("Reservas en el complejo más reservado", "entero", 1, None, "reservas"),
}
for motivo in MOTIVOS:
    METRICAS[f"cantidad_{motivo.lower()}"] = (f"Cancelaciones por {motivo}: cantidad", "entero", 0, None, f"motivo:{motivo}")
    METRICAS[f"porcentaje_{motivo.lower()}"] = (f"Cancelaciones por {motivo}: porcentaje", "numero", 0, 100, f"motivo:{motivo}")

METRICAS_CHOICES = [(clave, datos[0]) for clave, datos in METRICAS.items()]

# Selector simplificado. Se conserva el catálogo completo para reglas anteriores.
METRICAS_ADMIN = [
    ("reservas_finalizadas", "Partidos o encuentros terminados (cantidad)"),
    ("experiencias_respondidas", "Encuestas después de jugar respondidas (cantidad)"),
    ("calificacion_promedio", "Nota promedio de las experiencias (1 a 5)"),
    ("ultima_calificacion", "Nota de la última experiencia (1 a 5)"),
    ("cancelaciones_respondidas", "Encuestas de cancelación respondidas (cantidad)"),
    ("porcentaje_precio", "Cancelaciones por precio (% de encuestas respondidas)"),
    ("porcentaje_horario", "Cancelaciones por horario (% de encuestas respondidas)"),
    ("deporte_favorito", "Deporte más reservado (seleccionar deporte)"),
    ("reservas_deporte_favorito", "Encuentros en ese deporte (cantidad mínima)"),
    ("complejo_favorito", "Complejo más reservado (seleccionar complejo)"),
    ("reservas_complejo_favorito", "Encuentros en ese complejo (cantidad mínima)"),
]

OPERADORES = [("EQ", "Igual a"), ("GTE", "Mayor o igual a"), ("LTE", "Menor o igual a")]
ACCIONES = [
    ("EVALUAR_DESCUENTO", "Ofrecer descuento"),
    ("EVALUAR_BENEFICIO_FIDELIDAD", "Ofrecer beneficio de fidelidad"),
    ("BUSCAR_OTROS_HORARIOS", "Explorar horarios"),
    ("BUSCAR_OTRA_CANCHA", "Explorar otra cancha"),
    ("BUSCAR_ALTERNATIVAS", "Explorar alternativas"),
]
CATEGORIAS = [(v, v.title()) for v in ("PRECIO", "HORARIO", "UBICACION", "EXPERIENCIA", "FIDELIZACION", "CANCELACION", "GENERAL")]


def validar_condicion(metrica, operador, valor):
    if metrica not in METRICAS or operador not in dict(OPERADORES):
        raise ValidationError("Métrica u operador no permitido.")
    _, tipo, minimo, maximo, _ = METRICAS[metrica]
    if tipo in ("deporte", "complejo"):
        if operador != "EQ":
            raise ValidationError("Para elegir un deporte o complejo usa Exactamente (=).")
        from complejos.models import Cancha, Complejo
        if tipo == "deporte":
            if valor not in dict(Cancha.DEPORTES):
                raise ValidationError("Selecciona un deporte válido.")
            return valor
        if not str(valor).isascii() or not str(valor).isdigit() or len(str(valor)) > 18:
            raise ValidationError("Selecciona un complejo existente.")
        if not Complejo.objects.filter(pk=int(valor)).exists():
            raise ValidationError("El complejo seleccionado ya no existe.")
        return str(int(valor))
    if isinstance(tipo, tuple):
        if operador != "EQ" or valor not in tipo:
            raise ValidationError("Esta métrica exige igualdad y una opción válida: " + ", ".join(tipo))
        return valor
    try:
        numero = Decimal(str(valor))
        if not numero.is_finite() or numero < minimo or (maximo is not None and numero > maximo):
            raise ValueError
        if tipo == "entero" and numero != numero.to_integral_value():
            raise ValueError
        return numero
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError("El valor debe ser un número válido dentro del rango de la métrica.")


def validar_minimos_preferencias(condiciones):
    """Una identidad favorita necesita un mínimo explícito, además de su nombre."""
    for preferencia, cantidad in (("deporte_favorito", "reservas_deporte_favorito"),
                                 ("complejo_favorito", "reservas_complejo_favorito")):
        if any(c["metrica"] == preferencia for c in condiciones):
            try:
                tiene_minimo = any(c["metrica"] == cantidad and c["operador"] in ("GTE", "EQ")
                                   and Decimal(str(c["valor"])) >= 1 for c in condiciones)
            except (InvalidOperation, ValueError):
                tiene_minimo = False
            if not tiene_minimo:
                raise ValidationError("Agrega también la cantidad mínima de encuentros en ese deporte o complejo, usando Como mínimo o Exactamente y un valor de al menos 1.")
