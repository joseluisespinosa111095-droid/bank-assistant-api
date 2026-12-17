# NURA · Dos recorridos de aceptación para el piloto

Versión de referencia [ebd1d58](../README.md) · esquema 026 · 17 de diciembre de 2026. **La validación manual está pendiente.** La guía de inicio mide configuración y primeros registros. La aceptación exige comprobar el resultado y volver a encontrarlo al recargar.

## Preparación

Usar una organización de prueba por vertical, otra para comprobar aislamiento, contactos ficticios y un número de WhatsApp controlado por el equipo. Reservar los cierres y cobros para un entorno de prueba aislado. Anotar la versión, el dispositivo, el navegador, el rol y los valores iniciales de Resultados. Probar en un celular real en vertical y repetir en escritorio con registros distintos.

El superadministrador crea la organización y habilita CORE y el módulo correspondiente. El reloj de autonomía empieza cuando el dueño recibe acceso. Dejar que trabaje sin instrucciones del observador. Anotar el primer bloqueo, la ayuda requerida y el tiempo de trabajo activo. La meta es operar en 30–60 minutos o menos. Medir aparte la espera de respuesta del cliente, visita o pago.

## COMMERCE · De la propuesta al siguiente compromiso

El dueño puede ejecutar el recorrido completo. Repetir con un vendedor y entregar el cobro a un rol autorizado. Pueden registrar ventas y pagos OWNER_ADMIN, CREDIT_ADVISOR y OPERATIONS_OFFICER. SALES_AGENT puede cotizar y agendar.

### 1. Configurar el negocio

- **Acción** — Entrar como dueño, revisar el nombre, guardar el teléfono comercial y añadir logo o dirección si se usan. Abrir la guía de inicio.
- **Terminado** — Al recargar, la empresa y el teléfono son correctos y la guía reconoce la configuración. El logo es opcional.
- **En móvil** — Vigilar el prefijo del teléfono, el recorte del logo y que el teclado permita alcanzar Guardar.

### 2. Dar de alta un producto o servicio

- **Acción** — Crear en Catálogo el servicio “Limpieza” por $1,500 MXN y dejarlo activo.
- **Terminado** — Después de volver a entrar, el servicio aparece una sola vez y se puede seleccionar con ese precio al cotizar.
- **En móvil** — Revisar separadores de miles y decimales, doble toque al guardar y regreso desde el catálogo.

### 3. Crear la cotización

- **Acción** — Buscar o crear el contacto desde Nueva cotización. Añadir una limpieza, fijar la próxima acción para hoy y distinguir las condiciones para el cliente de las notas internas. Generar el PDF.
- **Terminado** — El folio guardado corresponde al contacto y suma $1,500 MXN. El PDF muestra la propuesta, sin notas internas, intereses ni calendario del simulador. La próxima acción se conserva.
- **En móvil** — Comprobar que el alta del contacto conserva el borrador, que la fecha cabe en pantalla y que la vista previa de impresión en iPhone corresponde al folio.

### 4. Enviar por WhatsApp

- **Acción** — Revisar destinatario y texto. Abrir WhatsApp, volver sin enviar y comprobar el contador. Después enviar al número de prueba, regresar a NURA y pulsar Confirmar envío.
- **Terminado** — Abrir WhatsApp por sí solo deja el contador igual. El destinatario de prueba recibe el mensaje correcto. Resultados cuenta una cotización con envío confirmado, incluso si se repite la confirmación en el periodo. Es una declaración del usuario, sin verificación automática de entrega.
- **En móvil** — Vigilar números sin prefijo, pérdida del folio al cambiar de app y exposición de notas internas. Revisar el texto y el PDF por separado.

### 5. Agendar una cita o registrar una venta

- **Acción** — Para una cita, usar Agendar cita desde la cotización y elegir una fecha futura. Para vender, marcarla como ganada, convertir el prospecto si procede, comprobar el cliente activo y usar Registrar venta. Elegir contado o mensualidades sin intereses.
- **Terminado** — La cita aparece en Agenda con el contacto y hora correctos y cuenta como conversión vinculada. Para venta aparece un folio VTA en Ventas y abonos. Marcar ganada por sí solo deja el contador de ventas sin cambios.
- **En móvil** — Comprobar que el contacto vinculado no cambia, revisar la zona horaria y distinguir la aceptación de la propuesta del registro de dinero. Ante una interrupción consultar el historial antes de reintentar.

### 6. Entregar recibo o dar seguimiento

- **Acción** — Si hubo pago, abrir su recibo y verificar el saldo. Si solo se agendó, atender o reprogramar la cita en Agenda y registrar el resultado del pendiente con la siguiente acción cuando corresponda.
- **Terminado** — El pago de contado de $1,500 deja saldo cero y un recibo por $1,500. En la ruta sin pago existe un resultado y una fecha vigente cuando se requiere continuar. La cita por sí sola no genera recibo.
- **En móvil** — Abrir el PDF, volver y revisar que el pago sigue siendo único. Comprobar que el teclado no tapa el resultado ni el botón de guardar.

### Prueba manual de COMMERCE

- [ ] En un periodo vacío crear dos cotizaciones. Enviar y confirmar ambas. Agendar dos citas desde la primera y vender la segunda de contado. Esperar dos cotizaciones, dos envíos confirmados, dos citas, una venta y **50 % de conversión a cita y 50 % a venta**. Reprogramar una cita y comprobar que el total de citas creadas se mantiene.
- [ ] Revisar Mis pendientes, registrar un resultado para la primera propuesta y comprobar que Seguimientos aumenta en uno. Revisar de nuevo al iniciar sesión. Las tasas usan cotizaciones creadas en el periodo y cada una cuenta una sola vez por indicador.
- [ ] En otra prueba registrar ortodoncia por $6,000 MXN, anticipo de $1,500 y tres mensualidades de $1,500. Tras el primer abono mensual quedan $3,000 y dos recibos, incluido el anticipo. Una cita por mensualidad suma una cita y deja intacta la conversión a cita vinculada.
- [ ] Verificar el traspaso de vendedor a responsable del cobro y comprobar que otra empresa no puede consultar la cotización ni el recibo.

## REAL_ESTATE · Del inventario privado al cierre

Piloto privado RE-01 a RE-04.1. OWNER_ADMIN administra inventario, fotos, venta y referido. SALES_AGENT consulta propiedades, vincula interesados, agenda y da seguimiento. Probar el traspaso entre ambos. Ver [reglas del piloto](REAL_ESTATE_PILOT.md).

### 1. Dar de alta un desarrollo o inmueble

- **Acción** — Crear un desarrollo y una unidad disponible A, o registrar la propiedad como independiente. Indicar ubicación, precio y moneda. Crear B para contrastar.
- **Terminado** — Tras recargar se puede encontrar A por disponibilidad y moneda, con folio, ubicación, precio y desarrollo correctos. El desarrollo por sí solo no permite hacer una visita a una unidad.
- **En móvil** — Vigilar la selección de desarrollo, códigos similares y la diferencia entre USD y MXN al editar.

### 2. Preparar la galería

- **Acción** — Abrir Fotos, confirmar derechos de uso, subir dos imágenes autorizadas y cambiar la portada.
- **Terminado** — El vendedor ve la portada elegida y las dos fotos de A al volver a entrar. B conserva su propia galería. El inventario es privado.
- **En móvil** — Probar orientación, archivos grandes y conexión lenta. Usar JPG, PNG o WebP estático. Comprobar qué ocurre con HEIC de iPhone y que un rechazo permite volver a elegir foto.

### 3. Registrar al interesado

- **Acción** — En Interesados buscar a Ana en CORE por nombre o teléfono y asociarla a A y a B. Si no existe, darla de alta en CORE primero.
- **Terminado** — Un solo contacto tiene dos oportunidades distintas, una por propiedad. Repetir la asociación a la misma unidad no debe duplicarla. Cada oportunidad tiene responsable.
- **En móvil** — Confirmar nombre, teléfono y folio antes de guardar, especialmente al regresar de otra ficha.

### 4. Agendar la visita

- **Acción** — Desde cada oportunidad reservar una visita en una fecha distinta. Consultar Agenda, reprogramar una y registrar asistencia o cancelación cuando corresponda.
- **Terminado** — Cada cita conserva su referencia al inmueble y contacto. La reprogramación conserva el vínculo y el historial. La visita de la otra propiedad sigue intacta.
- **En móvil** — Comparar hora del CRM con la del teléfono y revisar los avisos de conflicto. La agenda es compartida. Evitar datos de comisión en notas.

### 5. Dar seguimiento por inmueble

- **Acción** — En Interesados elegir Programar seguimiento, guardar acción y fecha futura de hoy. Revisar el responsable. Abrir la oportunidad desde Mis pendientes, registrar el resultado y definir el siguiente paso.
- **Terminado** — El vendedor asignado encuentra la tarea correcta. Al reasignarla, cambia de cola y conserva fecha y texto. Una visita pendiente suprime el aviso automático de falta de acción. Una tarea explícita sigue siendo independiente.
- **En móvil** — Revisar el día al cruzar zonas horarias. La fecha del seguimiento se captura en la zona del dispositivo. Comprobar el folio antes de resolver una tarea cuando dos oportunidades tienen el mismo nombre.

### 6. Cerrar y conciliar el referido, si aplica

- **Acción** — Si hay un socio, registrar antes del cierre su referencia única, comisión y participación. Resolver todas las visitas abiertas de la unidad. El dueño confirma la venta con precio final y moneda. Solo tras recibir el pago externo del referido, registrar importe y comprobante.
- **Terminado** — A queda vendida, las demás oportunidades abiertas de A quedan perdidas y sus tareas se retiran. B conserva su estado. Con referido, la estimación pasa a pendiente y después a recibido. Una venta directa termina sin referido. El cobro registra la parte de la comisión que recibe tu negocio. El precio del inmueble se guarda en el cierre.
- **En móvil** — Leer de nuevo unidad, moneda, porcentajes y comprobante. La venta cerrada no se reabre y el cobro del referido es único, sin abonos ni reversión en esta versión.

### Prueba manual de REAL_ESTATE

- [ ] Probar A y B con Ana y un segundo interesado en A. Intentar cerrar A con una visita abierta y verificar que se bloquea. Resolver las visitas, vender A a Ana y confirmar que solo se pierde la oportunidad competidora de A. Revisar que B conserva su responsable y próximo paso.
- [ ] Usar precio de lista de USD 200,000, comisión del 5 % y participación del 30 %. Esperar USD 3,000 estimados. Cerrar en USD 180,000 y comprobar USD 2,700 pendientes. Registrar el comprobante de prueba por USD 2,700 y verificar un único cobro recibido. Probar aparte un cierre directo.
- [ ] Revisar la venta en Resultados de Inmuebles y la retirada de tareas. El porcentaje de primeras visitas atendidas que llegan a oferta en 45 días, sin observaciones completas, puede quedar vacío.
- [ ] Verificar que el vendedor no puede confirmar venta ni acceder a referidos. En la segunda empresa comprobar que no se ven fotos ni oportunidades de la primera. Comprobar que una organización sin REAL_ESTATE conserva su operación habitual.

## Decisión por vertical

Registrar por prueba la fecha, versión, rol, dispositivo, folios ficticios, resultado esperado y observado, tiempo activo y ayuda requerida. Marcar cada prueba como aprobada, fallida o pendiente. Adjuntar evidencia sin datos personales.

**Listo para piloto supervisado** cuando se completan los seis pasos y todas las pruebas de la vertical en ambos dispositivos, con permisos correctos y datos persistentes. El dueño debe poder llegar al primer flujo operativo y entender su cola sin ayuda en un máximo de 60 minutos de trabajo activo. Repetir la operación con otro usuario para comprobar el traspaso.

**Detener el piloto** ante exposición entre empresas, notas privadas compartidas, cierres o pagos duplicados, errores de saldo o moneda, pérdida de vínculos o bloqueo de una acción esencial en móvil. Corregir y repetir el caso antes de aprobar. Si falta evidencia, dejar la vertical pendiente aunque la guía marque 100 %.
