# ACTA DE VISITA PREVIA A LA CERTIFICACIÓN ENERGÉTICA

*(Conforme al art. 6.5 del Real Decreto 390/2021, de 1 de junio)*

**Expediente:** `{{ expediente.id }}` · **Actuación:** {{ expediente.familia_label }}

---

## 1. Datos del inmueble

- **Dirección completa:** {{ inmueble.direccion or '[Dirección pendiente]' }}{% if inmueble.escalera_piso_puerta %}, {{ inmueble.escalera_piso_puerta }}{% endif %}{% if inmueble.codigo_postal %}, {{ inmueble.codigo_postal }}{% endif %}{% if inmueble.municipio %} {{ inmueble.municipio }}{% endif %}
- **Referencia catastral:** `{{ inmueble.referencia_catastral or '[Referencia catastral pendiente]' }}`

## 2. Intervinientes
{%- set interviniente_nombre = inmueble.representante_autorizado if (inmueble.tramita_tercero and inmueble.representante_autorizado) else (inmueble.titular_nombre or '[Nombre y Apellidos]') -%}
{%- set interviniente_nif = inmueble.representante_nif if (inmueble.tramita_tercero and inmueble.representante_nif) else (inmueble.titular_nif or '[---]') -%}
{%- set interviniente_rol = 'Representante' if (inmueble.tramita_tercero and inmueble.representante_autorizado and inmueble.interviniente_calidad == 'Propietario') else (inmueble.interviniente_calidad or 'Propietario') %}

- **Técnico certificador:** D./Dña. **{{ draft.technician_name or '[Nombre y Apellidos]' }}**, con NIF **{{ draft.technician_nif or '[---]' }}**, Titulación: **{{ draft.technician_qualification or '[Arquitecto Técnico / Ingeniero Industrial]' }}**, Colegiado nº **{{ draft.technician_collegiate_no or '[---]' }}** en el **{{ draft.technician_college or '[COAATTB / Enginyers BCN]' }}**.
- **Propietario / Representante:** D./Dña. **{{ interviniente_nombre }}**, con NIF **{{ interviniente_nif }}**, en calidad de **{{ interviniente_rol }}**.

## 3. Declaración de hechos

Las partes firmantes hacen constar de manera fehaciente que el técnico arriba indicado se ha personado físicamente en el inmueble referenciado el día **{{ draft.inspection_date or '[DIA / MES / AÑO]' }}** a las **{{ draft.inspection_time or '10:30' }} horas**, realizando las siguientes actuaciones:

- Toma de medidas geométricas de estancias, alturas libres y cálculo de envolvente térmica.
- Identificación y medición de huecos (ventanas, carpinterías, vidrios) y protecciones solares.
- Inspección visual y toma de datos de las placas de características técnicas de los sistemas de ACS ({{ inmueble.sistema_acs or 'sistema de ACS instalado' }}) y climatización ({{ inmueble.sistema_climatizacion or inmueble.sistema_calefaccion or inmueble.sistema_refrigeracion or 'sistema de climatización instalado' }}).
- Registro fotográfico del estado actual del inmueble, envolvente e instalaciones.

En prueba de conformidad y para que conste ante el **{% if inmueble.ccaa == 'ES-CT' %}Institut Català d'Energia (ICAEN){% else %}{{ pkg.portal_name }}{% endif %}** y a los efectos del RD 390/2021, se firma la presente acta por duplicado.

En **{{ inmueble.municipio or '[CIUDAD]' }}**, a **{{ draft.inspection_date or generated_at[:10] }}**.

---

| Firma del Propietario / Representante | Firma y sello del Técnico Certificador |
| :---: | :---: |
| &nbsp;<br>&nbsp;<br>&nbsp; | &nbsp;<br>&nbsp;<br>&nbsp; |
| **{{ interviniente_nombre }}** | **{{ draft.technician_name or '[Nombre y Apellidos]' }}** |
| NIF: {{ interviniente_nif }} · {{ interviniente_rol }} | Col. nº {{ draft.technician_collegiate_no or '[---]' }} · {{ draft.technician_college or '[COAATTB / Enginyers BCN]' }} |
