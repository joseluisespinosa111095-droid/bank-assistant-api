# NURA · Piloto privado de inmuebles

## Alcance del piloto

La organización necesita CORE y REAL_ESTATE. Cada empresa debe activar su módulo por separado desde la administración de plataforma. El inventario permanece privado. Ningún flujo crea anuncios públicos, entrega datos a socios, factura ni transfiere dinero.

| Función | OWNER_ADMIN | SALES_AGENT |
|---|---|---|
| Consultar inventario y fotos | Sí | Sí |
| Editar propiedades y administrar fotos | Sí | No |
| Asociar prospectos o clientes del negocio, agendar visitas y cambiar etapa | Sí | Sí |
| Confirmar venta, ver referidos y registrar cobro | Sí | No |

Las visitas se guardan en la Agenda compartida de CORE, con el folio de inmueble en la nota. Quienes tienen acceso a esa agenda pueden ver las citas. No poner condiciones de comisión ni información confidencial en notas. La fecha que se captura se interpreta con la zona horaria del CRM. El vínculo usa la referencia de la interacción para conservar el historial al reprogramar. El contacto de la oportunidad se resuelve con la conversión registrada por CORE.

## Recorrido de aceptación con datos ficticios

1. En Inmuebles, crear una casa independiente y dos departamentos en un desarrollo. Confirmar las ubicaciones, folios y moneda.
2. Abrir Fotos y confirmar autorización de uso. Subir dos imágenes, cambiar portada y revisar la vista del vendedor. Probar que una segunda empresa no puede consultar los archivos de la primera.
3. En Interesados, buscar un prospecto de CORE por nombre o teléfono. Asociarlo a dos unidades y agendar visitas en días distintos. En Agenda, cancelar una visita y atender la otra. Verificar que cada actividad corresponde a su propiedad.
4. Abrir Referido dentro de una oportunidad para registrar socio, referencia única, comisión total y participación. Los porcentajes son independientes y admiten dos decimales. Verificar el importe en Referidos.
5. Resolver en Agenda todas las visitas de la unidad antes de cerrar. Registrar la venta desde Interesados indicando el precio final y moneda. La venta marca como perdidas las otras oportunidades abiertas de esa unidad. Una venta cerrada no se puede reabrir desde esta versión.
6. El administrador puede registrar un único cobro final externo una vez confirmada la venta. La cifra se guarda en la moneda del cierre, con referencia de comprobante. Verificar el importe antes de confirmar. No hay abonos parciales ni reversión en esta versión.

## Capacidad y operación

- Hasta 16 fotos por unidad. Se aceptan JPG, PNG y WebP estáticos de hasta 12 MiB y 25 megapíxeles. Las imágenes se convierten a JPEG sin metadatos. Se guarda la copia optimizada de hasta 1920 píxeles y su miniatura en PostgreSQL. Conservar originales fuera de NURA. Medir crecimiento y tamaño de respaldos antes de ampliar el piloto.
- La estimación aplica ambas tasas y redondea al centavo al final. Mientras la oportunidad está abierta usa precio de lista. En venta ganada usa precio de cierre. Al descartarla la estimación pasa a cero. Cada referencia corresponde a una oportunidad dentro de la empresa.
- Antes de producción comprobar la revisión instalada y respaldar. Las migraciones 022 a 026 corresponden a inventario, fotos, oportunidades, referidos y seguimientos. Coordinar la actualización con el arranque de la aplicación que exige 026. Probar en una copia y verificar restauración. Las migraciones se niegan a eliminar tablas con datos.
- Para suspender el piloto desactivar REAL_ESTATE en la organización. El historial y las citas de CORE se conservan. La reducción de versión requiere plan de restauración si ya se capturaron datos.

## RE-04.1 · Seguimiento por propiedad

La guía de inicio comprueba la primera unidad, el primer interesado, una visita vinculada y un seguimiento guardado, además de los pasos comunes de configuración y revisión de pendientes. Una organización con COMMERCE conserva los pasos de su propio flujo.

1. Abrir Inmuebles → Interesados y elegir Programar seguimiento. Guardar una acción concreta y una fecha futura. La captura indica la zona horaria del dispositivo y se guarda en UTC. El día de trabajo se delimita según CRM_TIMEZONE.
2. El creador queda a cargo de la oportunidad. El administrador puede reasignarla a otro administrador o vendedor activo de la misma empresa sin cambiar la fecha. En Tu Día el administrador ve los pendientes inmobiliarios del equipo y el vendedor los asignados a él. La ficha de interesados continúa compartida dentro del equipo comercial.
3. Tu Día muestra compromisos de hoy y vencidos. También destaca las ofertas y negociaciones sin próximo paso y las oportunidades cuyo responsable ya no está habilitado. Si hay una visita pendiente, Agenda conserva la cita y se omite el recordatorio automático de falta de acción. Una tarea adicional capturada expresamente es independiente.
4. En Abrir oportunidad, registrar el resultado y, si procede, la siguiente acción. Reprogramar conserva el compromiso original. Las oportunidades en interés sin cita ni tarea aparecen en Enfriándose tras 72 horas desde el último seguimiento completado o la creación. Al cerrar, se retiran las tareas de las oportunidades cerradas. Vender una unidad resuelve las demás oportunidades de esa unidad.
5. Probar con dos casas y una misma persona. Descartar una y comprobar que la otra conserva fecha, responsable y texto. Reasignarla y confirmar que el vendedor anterior ya no tiene ese pendiente en su cola.

### Resultados para el administrador

- Abiertas ahora es el inventario de oportunidades en curso. Nuevas, visitas agendadas, visitas atendidas y ventas se cuentan por evento dentro del periodo. Los importes son precios finales por moneda, no cobros ni comisiones.
- Puntualidad divide las acciones completadas a tiempo entre los compromisos vencidos en el periodo. Se excluye el cierre anterior al vencimiento. Una reprogramación no demuestra contacto y la fecha sustituida sigue contando al vencer.
- Para medir la primera visita atendida que llegó a oferta se desplaza el periodo 45 días hacia atrás. Cada oportunidad cuenta una vez. Debe existir una entrada a la etapa Oferta dentro de los 45 días siguientes a esa primera asistencia. Sin observaciones completas se omite el porcentaje.
- Revisión 026 crea re_followups sin inventar seguimientos históricos. No ejecutar un downgrade con registros. Mantener historial y usar una versión compatible si hay que corregir la aplicación.
