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
- Antes de producción comprobar la revisión instalada y respaldar. Las migraciones 022 a 025 corresponden a inventario, fotos, oportunidades y referidos. Coordinar la actualización con el arranque de la aplicación que exige 025. Probar en una copia y verificar restauración. Las migraciones se niegan a eliminar tablas con datos.
- Para suspender el piloto desactivar REAL_ESTATE en la organización. El historial y las citas de CORE se conservan. La reducción de versión requiere plan de restauración si ya se capturaron datos.
