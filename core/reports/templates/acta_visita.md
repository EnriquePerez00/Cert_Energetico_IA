# ACTA DE VISITA PREVIA A LA CERTIFICACIÓN ENERGÉTICA

*(Conforme al art. 6.5 del Real Decreto 390/2021, de 1 de junio)*

**Expediente:** `{{ expediente.id }}` · **Actuación:** {{ expediente.familia_label }}

---

## 1. Datos del inmueble

{%- if blank_mode %}
- **Dirección completa:** ___________________________________________________________________
- **Referencia catastral:** ____________________
{%- else %}
- **Dirección completa:** {{ inmueble.direccion or '[Dirección pendiente]' }}{% if inmueble.escalera_piso_puerta %}, {{ inmueble.escalera_piso_puerta }}{% endif %}{% if inmueble.codigo_postal %}, {{ inmueble.codigo_postal }}{% endif %}{% if inmueble.municipio %} {{ inmueble.municipio }}{% endif %}
- **Referencia catastral:** `{{ inmueble.referencia_catastral or '[Referencia catastral pendiente]' }}`
{%- endif %}

## 2. Intervinientes
{%- set interviniente_nombre = inmueble.representante_autorizado if (inmueble.tramita_tercero and inmueble.representante_autorizado) else (inmueble.titular_nombre or '[Nombre y Apellidos]') -%}
{%- set interviniente_nif = inmueble.representante_nif if (inmueble.tramita_tercero and inmueble.representante_nif) else (inmueble.titular_nif or '[---]') -%}
{%- set interviniente_rol = 'Representante' if (inmueble.tramita_tercero and inmueble.representante_autorizado and inmueble.interviniente_calidad == 'Propietario') else (inmueble.interviniente_calidad or 'Propietario') %}

{%- if blank_mode %}
- **Técnico certificador:** D./Dña. ______________________________, con NIF ____________, Titulación: ______________________________, Colegiado nº ____________ en el ______________________________.
- **Propietario / Representante:** D./Dña. ______________________________, con NIF ____________, en calidad de ______________________________.
{%- else %}
- **Técnico certificador:** D./Dña. **{{ draft.technician_name or '[Nombre y Apellidos]' }}**, con NIF **{{ draft.technician_nif or '[---]' }}**, Titulación: **{{ draft.technician_qualification or '[Arquitecto Técnico / Ingeniero Industrial]' }}**, Colegiado nº **{{ draft.technician_collegiate_no or '[---]' }}** en el **{{ draft.technician_college or '[COAATTB / Enginyers BCN]' }}**.
- **Propietario / Representante:** D./Dña. **{{ interviniente_nombre }}**, con NIF **{{ interviniente_nif }}**, en calidad de **{{ interviniente_rol }}**.
{%- endif %}

## 3. Declaración de hechos

{%- if blank_mode %}
Las partes firmantes hacen constar de manera fehaciente que el técnico arriba indicado se ha personado físicamente en el inmueble referenciado el día **________/________/________** a las **__________ horas**, realizando las siguientes actuaciones:
{%- else %}
Las partes firmantes hacen constar de manera fehaciente que el técnico arriba indicado se ha personado físicamente en el inmueble referenciado el día **{{ draft.inspection_date or '[DIA / MES / AÑO]' }}** a las **{{ draft.inspection_time or '10:30' }} horas**, realizando las siguientes actuaciones:
{%- endif %}

- Toma de medidas geométricas de estancias, alturas libres y cálculo de envolvente térmica.
- Identificación y medición de huecos (ventanas, carpinterías, vidrios) y protecciones solares.
- Inspección visual y toma de datos de las placas de características técnicas de los sistemas de ACS ({{ inmueble.sistema_acs or 'sistema de ACS instalado' }}) y climatización ({{ inmueble.sistema_climatizacion or inmueble.sistema_calefaccion or inmueble.sistema_refrigeracion or 'sistema de climatización instalado' }}).
- Registro fotográfico del estado actual del inmueble, envolvente e instalaciones.

## 3.1. Datos técnicos capturados en la visita

{%- if blank_mode %}
- **Altura libre de estancias:** __________m
- **Superficie útil:** __________m²
- **Año de construcción:** __________
- **Sistema constructivo:** _____________________________
- **Tipo de ventanas:** _____________________________
- **Sistema ACS:** _____________________________
- **Sistema de calefacción:** _____________________________
{%- else %}
- **Altura libre de estancias:** {{ inmueble.altura_libre_m or '[Pendiente]' }} m
- **Superficie útil:** {{ inmueble.superficie_util_m2 or '[Pendiente]' }} m²
- **Año de construcción:** {{ inmueble.anio_construccion or '[Pendiente]' }}
- **Sistema constructivo:** {{ inmueble.sistema_constructivo or '[Pendiente]' }}
- **Tipo de ventanas:** {{ inmueble.tipo_ventanas or '[Pendiente]' }}
- **Tipo de vidrio:** {{ inmueble.tipo_vidrio or '[Pendiente]' }}
- **Protecciones solares:** {{ inmueble.protecciones_solares or '[Sin protección solar]' }}
- **Sistema ACS:** {{ inmueble.sistema_acs or '[Pendiente]' }}
- **Sistema de calefacción:** {{ inmueble.sistema_calefaccion or '[Pendiente]' }}
- **Notas del técnico:** {{ draft.technician_notes or '[Sin observaciones]' }}
{%- endif %}


{%- if blank_mode %}
En prueba de conformidad y para que conste ante el **{% if inmueble.ccaa == 'ES-CT' %}Institut Català d'Energia (ICAEN){% else %}autoridad competente{% endif %}** y a los efectos del RD 390/2021, se firma la presente acta por duplicado.

En **________**, a **________/________/________**.
{%- else %}
En prueba de conformidad y para que conste ante el **{% if inmueble.ccaa == 'ES-CT' %}Institut Català d'Energia (ICAEN){% else %}{{ pkg.portal_name }}{% endif %}** y a los efectos del RD 390/2021, se firma la presente acta por duplicado.

En **{{ inmueble.municipio or '[CIUDAD]' }}**, a **{{ draft.inspection_date or generated_at[:10] }}**.
{%- endif %}

---

{%- if blank_mode %}
| Firma del Propietario / Representante | Firma y sello del Técnico Certificador |
| :---: | :---: |
| &nbsp;<br>&nbsp;<br>&nbsp;<br>&nbsp; | &nbsp;<br>&nbsp;<br>&nbsp;<br>&nbsp; |
| ____________________________<br>Nombre | ____________________________<br>Nombre |
| ____________________________<br>NIF | Col. nº ____________________________<br>Colegio |
{%- else %}
| Firma del Propietario / Representante | Firma y sello del Técnico Certificador |
| :---: | :---: |
| &nbsp;<br>&nbsp;<br>&nbsp; | &nbsp;<br>&nbsp;<br>&nbsp; |
| **{{ interviniente_nombre }}** | **{{ draft.technician_name or '[Nombre y Apellidos]' }}** |
| NIF: {{ interviniente_nif }} · {{ interviniente_rol }} | Col. nº {{ draft.technician_collegiate_no or '[---]' }} · {{ draft.technician_college or '[COAATTB / Enginyers BCN]' }} |
{%- endif %}
