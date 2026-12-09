from reservas.models import AsignacionPromocion
from django.db.models import (
    Count, Sum, Avg, Max, Min, Q, F
)

def obtener_informe_promociones():

    asignaciones = AsignacionPromocion.objects.all()

    usuarios_con_promociones = (
        asignaciones
        .values("cliente_id")
        .distinct()
        .count()
    )

    usuarios_que_utilizaron = (
        asignaciones
        .filter(estado="UTILIZADA")
        .values("cliente_id")
        .distinct()
        .count()
    )

    return {
        "usuarios_con_promociones": usuarios_con_promociones,
        "usuarios_que_utilizaron": usuarios_que_utilizaron,
    }

def obtener_informe_por_campaña():
    resultado =(
        AsignacionPromocion.objects.
        values("promocion__codigo")
        .annotate(
            usuarios_asignados=Count("cliente_id", distinct=True),
            usuarios_utilizaron=Count("cliente_id",
            filter=Q(estado="UTILIZADA"),Distinct=True)        
        )
        .order_by("promocion__codigo")
    )
    informe=[]

    for fila in resultado:
        asignados= fila["usuarios_asignados"]
        utilizados= fila["usuarios_utilizaron"]

        porcentaje= (utilizados/asignados)*100 if asignados>0 else 0

        informe.append( {
            "codigo_campaña": fila["promocion__codigo"],
            "usuarios_asignados": asignados,
            "usuarios_utilizaron": utilizados,
            "porcentaje_utilizacion": porcentaje
        }
        )

    return informe