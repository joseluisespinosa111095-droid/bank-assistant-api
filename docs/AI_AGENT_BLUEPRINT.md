# NURA — Blueprint de Arquitectura IA, Email y Roadmap Modular

- **Fecha:** 2026-12-10
- **Baseline de referencia:** `main @ 37e783c` · `alembic_version = 019` · Infraestructura A2 ratificada (`docs/EV_A2_2026-12-10.md`)
- **Ámbito:** Evolución incremental hacia Copiloto Interno IA, Email Transaccional 1 a 1, Agente Comercial WhatsApp y Campañas por Email sin interrumpir el arranque del piloto comercial.

---

## 1. Principios de Arquitectura (Invariantes)

1. **Esquema congelado en `019` durante el arranque del piloto (`Dental Ángeles`):** Toda mejora inicial (Quick Win #1 y Fase 1) opera sobre el esquema vigente sin crear migraciones ni alterar tablas en `Nuradb`.
2. **Separación estricta de módulos (`CORE` / `COMMERCE` / `LENDING`):** Ningún flujo ni prompt de IA contamina vocabulario ni capacidades entre verticales; las herramientas (*tools*) solo se registran si `is_module_enabled(db, tenant_id, module)` es verdadero (fail-closed) y `tenant_id` jamás es un parámetro controlable por el LLM.
3. **Precios y cálculos 100% deterministas en servidor:** El LLM nunca inventa precios, descuentos ni totales. Solo selecciona `item_id` y `quantity` del catálogo activo (`CommerceItemModel`) y delega el cálculo y congelado histórico en `services/commerce.py` (y en `services/financial_engine.py` cuando aplique simulación informativa).
4. **Identidad, RBAC y auditoría explícita:**
   - El **Copiloto Interno** hereda exactamente los permisos y `tenant_id` del usuario autenticado (`OWNER_ADMIN` vs. vendedor `SALES_AGENT`), confirmando toda escritura en la interfaz.
   - Los **Agentes Autónomos / Semi-Autónomos** futuros operarán con un usuario de sistema por tenant (`role="AI_SALES_AGENT"`, sin inicio de sesión interactivo), cumpliendo las FKs compuestas `(tenant_id, user_id)` y registrando trazabilidad completa en `audit_logs`, `interactions` y `follow_up_logs`.
5. **Concurrencia ligera en PostgreSQL sin Redis en Render Starter:**
   - Cola asíncrona sobre PostgreSQL (`FOR UPDATE SKIP LOCKED`) dentro del ciclo de vida del servicio web (sin Redis ni workers pesados en esta etapa).
   - **Disciplina de pool (`pool_size=5, max_overflow=3`):** cerrar siempre la sesión SQLAlchemy antes de cualquier llamada HTTP externa (Gemini, Resend o Meta Graph API) para no retener conexiones ociosas.

---

## 2. Quick Win #1 — Email 1 a 1 (`0` migraciones · `019` intacta)

- **Adaptador real en `services/external/email.py` vía Resend:** Sustituir el modo `NONE` actual por un adaptador productivo controlado por `EMAIL_PROVIDER=RESEND` y clave de API en variables de entorno, activando automáticamente `is_email_delivery_configured() -> True`.
- **Remitente multi-tenant sin fricción DNS para PyMEs:**
  - `From: <Nombre del Negocio> vía NURA <notificaciones@dominio-nura>`
  - `Reply-To: <correo de contacto del negocio>`
  - Evita exigir registros SPF/DKIM propios a cada PyME al iniciar, manteniendo las respuestas del cliente directo en la bandeja del negocio.
- **Casos de uso inmediatos habilitados:**
  1. Envío de cotizaciones (`COT-XXXXX`) y seguimientos comerciales 1 a 1 por correo electrónico.
  2. Restablecimiento de contraseña autoservicio sobre el flujo ya existente (`POST /api/auth/password-reset/request` y `PasswordResetTokenModel`), manteniendo el reset asistido por `OWNER_ADMIN` como respaldo.

---

## 3. Fase 1 — Copiloto Interno IA (`0` migraciones · `019` intacta)

- **Extracción de servicios reutilizables (`CORE`):**
  - Extraer creación/deduplicación de prospectos y programación/disponibilidad de agenda desde `routers/leads.py` hacia `services/leads.py` y `services/calendar.py` (funciones Python puras desacopladas de HTTP/CSRF).
  - Esta capa de servicios sirve simultáneamente para los routers actuales, el Copiloto interno en proceso y un eventual conector externo tipo MCP.
- **Soporte `COMMERCE` en `services/external/gemini.py`:**
  - Incorporar la rama `COMMERCE` en `AIService.build_system_rules()` y habilitar *Function Calling* acotado sobre **Gemini 2.5 Flash** (`google-genai`), respetando los módulos activos del tenant.
- **Patrón "Leer contexto → Proponer acción en 1 clic":**
  - El Copiloto lee **`Tu Día en NURA`**, el catálogo activo y las cotizaciones abiertas del tenant para proponer borradores listos para confirmar en 1 clic por el vendedor:
    - Borrador de alta de prospecto (con deduplicación previa por teléfono).
    - Borrador de cotización armada con ítems reales del catálogo y precios del servidor.
    - Redacción de mensaje de seguimiento listo para `wa.me` o correo 1 a 1.
  - Cero envíos autónomos al cliente final; también funciona como *sandbox* de pruebas antes de conectar WhatsApp.

---

## 4. Fase 2 — Agente WhatsApp + Campañas Masivas por Email (`Migración 020` aditiva)

### 4.1 Agente Recepcionista / Comercial en WhatsApp
- **Integración oficial Meta WhatsApp Cloud API (*Coexistence*):** Permite que el negocio conserve su número actual y su app móvil de WhatsApp Business; NURA procesa `messages` y escucha `smb_message_echoes` para pausar automáticamente la IA (`HUMAN_TAKEOVER` 24 h) cuando un humano contesta desde el celular.
- **Debouncing de mensajes ráfaga:** Webhook verificado por HMAC (`X-Hub-Signature-256`) con deduplicación por `wamid` y ventana de agrupación (~`4.5 s`) en PostgreSQL antes de invocar al modelo, evitando respuestas duplicadas y sobrecosto de tokens.
- **Identidad y permisos (`AI_SALES_AGENT`):** Usuario de sistema por tenant que atiende dudas con precios reales del catálogo, captura/califica prospectos, consulta horarios libres y escala a humano (`Tu Día en NURA`) ante descuentos no autorizados, quejas, comprobantes de pago o solicitud explícita del cliente.
- **Convivencia:** El flujo actual `services/whatsapp_helper.py` (`wa.me`) permanece intacto para tenants en plan base sin add-on de WhatsApp API.
- **Tablas aditivas previstas (`020`):** `whatsapp_channels`, `external_threads`, `external_messages` (y opcionalmente `created_by_user_id` / estado `draft` en `commerce_quotes`).

### 4.2 Campañas Masivas por Email (Email Marketing)
- **Aislamiento de reputación:** Enviar campañas desde un **subdominio dedicado** (ej. `avisos.<dominio-nura>`) separado del subdominio transaccional (`notificaciones.`) para proteger la entregabilidad de correos críticos (recuperación de acceso y cotizaciones 1 a 1).
- **Cumplimiento y baja en 1 clic:** Incorporar campo `email_opt_out` en contactos (`leads`/`customers`) y cabeceras `List-Unsubscribe` / `List-Unsubscribe-Post` de baja en 1 clic respetadas estrictamente antes de cada envío.
- **Ejecución sin bloquear el worker de Render:** Despacho vía API de lotes/broadcast (*Batch/Broadcast* de Resend) o cola progresiva en PostgreSQL con ritmo controlado y topes mensuales por plan.
- **Tablas aditivas previstas (`020`):** `email_campaigns` y `email_campaign_recipients` (auditoría de destinatarios, estados de entrega/rebote y consumo mensual por tenant).

---

## 5. Fase 3 — Semi-Autónomo Completo (`Migración 021` menor)

- **Envío directo de PDFs marca blanca por WhatsApp:** Generación server-side del PDF comercial de cotización y envío adjunto a través de **Meta Media API** dentro de la conversación activa.
- **Recordatorios *Utility* y seguimientos automáticos:**
  - Recordatorios automáticos de citas (`24 h` antes) usando plantillas *Utility* aprobadas por Meta con confirmación interactiva (`Asistiré` / `Reagendar`) sincronizada con la agenda del CRM.
  - Seguimientos comerciales programados **Día +1 / +3 / +7** para cotizaciones abiertas aprobadas por el negocio, sujetos a topes de gasto/tokens por tenant y pausa inmediata ante respuesta humana.
- **Alcance de migración `021` (menor/aditiva):** Registro de plantillas aprobadas de Meta por tenant/canal y métricas agregadas de consumo y conversión del agente.
