"""Parsers especializados para campos del Field Registry."""
import re
from datetime import datetime, timedelta
from typing import Any, Optional

def parse_telefono_es(value: Any) -> Optional[str]:
    """Valida y normaliza teléfono español: 9 dígitos comenzando con 6-9."""
    if not value or not isinstance(value, str):
        return None
    cleaned = re.sub(r'[\s\-\(\)\.]+', '', value)
    if cleaned.startswith('+34'):
        cleaned = cleaned[3:]
    elif cleaned.startswith('0034'):
        cleaned = cleaned[4:]
    if re.match(r'^[6789]\d{8}$', cleaned):
        return cleaned
    return None

def parse_email(value: Any) -> Optional[str]:
    """Valida formato de email."""
    if not value or not isinstance(value, str):
        return None
    email_regex = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    if re.match(email_regex, value.strip()):
        return value.strip().lower()
    return None

def parse_escalera_piso_puerta(value: Any) -> Optional[str]:
    """Normaliza escalera/planta/puerta. Acepta: '3º 2ª', 'Esc. A, 3º 2ª', 'bajo puerta 1', etc."""
    if not value or not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or len(cleaned) > 35:
        return None
    if re.search(r'(?:\d{1,2}\s*[ºª°]|bajo|baix|ático|atico|entresuelo|principal|piso|planta|puerta)', cleaned, re.IGNORECASE):
        return cleaned
    return None

def parse_fecha_relativa_o_iso(value: Any) -> Optional[str]:
    """Convierte fecha relativa (hoy, mañana, ayer) o ISO (2026-12-15) a formato ISO."""
    if not value or not isinstance(value, str):
        return None
    cleaned = value.strip().lower()
    hoy = datetime.now().date()
    if cleaned in ["hoy", "today", "now"]:
        return hoy.isoformat()
    elif cleaned in ["mañana", "tomorrow"]:
        return (hoy + timedelta(days=1)).isoformat()
    elif cleaned in ["ayer", "yesterday"]:
        return (hoy - timedelta(days=1)).isoformat()
    for fmt in ["%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y"]:
        try:
            parsed = datetime.strptime(cleaned, fmt).date()
            return parsed.isoformat()
        except ValueError:
            pass
    return None

def parse_hora_hm(value: Any) -> Optional[str]:
    """Valida y normaliza hora en formato HH:MM (24h)."""
    if not value or not isinstance(value, str):
        return None
    cleaned = value.strip().replace('.', ':').replace(' ', '')
    if re.match(r'^([01]\d|2[0-3]):([0-5]\d)$', cleaned):
        return cleaned
    if re.match(r'^([01]\d|2[0-3])([0-5]\d)$', cleaned):
        return f"{cleaned[:2]}:{cleaned[2:]}"
    return None

def parse_motivo_solicitud(value: Any) -> Optional[str]:
    """Normaliza motivo a: alquiler, venta, obra_nueva, reforma, ite, vut."""
    if not value or not isinstance(value, str):
        return None
    cleaned = value.lower()
    patterns = {
        "alquiler": [r"alquil", r"arrend"],
        "venta": [r"vent", r"compraventa"],
        "obra_nueva": [r"obra nueva", r"nueva construcción", r"promoción nueva"],
        "reforma": [r"reform", r"rehabilit", r"ampliac"],
        "ite": [r"ite", r"inspección técnica"],
        "vut": [r"vut", r"uso turístico"],
    }
    for enum_val, patterns_list in patterns.items():
        for pattern in patterns_list:
            if re.search(pattern, cleaned):
                return enum_val
    return None

def parse_numero_positivo(value: Any) -> Optional[float]:
    """Valida número positivo para superficie (10–50000 m²)."""
    if value is None:
        return None
    try:
        num = float(str(value).replace(",", ".").strip())
        if 10.0 <= num <= 50000.0:
            return num
    except (ValueError, AttributeError):
        pass
    return None

def parse_numero_positivo_altura(value: Any) -> Optional[float]:
    """Valida número positivo para altura (1.8–12.0 m)."""
    if value is None:
        return None
    try:
        num = float(str(value).replace(",", ".").strip())
        if 1.8 <= num <= 12.0:
            return num
    except (ValueError, AttributeError):
        pass
    return None

def parse_anio(value: Any) -> Optional[int]:
    """Valida año (1800–2030)."""
    if value is None:
        return None
    try:
        year = int(str(value).strip())
        if 1800 <= year <= 2030:
            return year
    except (ValueError, AttributeError):
        pass
    return None

def parse_orientacion(value: Any) -> Optional[str]:
    """Normaliza orientación: N, S, E, O, NE, NO, SE, SO."""
    if not value or not isinstance(value, str):
        return None
    cleaned = value.upper().strip()
    patterns = {
        "N": [r"^N$", r"NORTE"],
        "S": [r"^S$", r"SUR"],
        "E": [r"^E$", r"ESTE"],
        "O": [r"^O$", r"OESTE", r"OCCIDENTE"],
        "NE": [r"^NE$", r"NORESTE"],
        "NO": [r"^NO$", r"NOROESTE"],
        "SE": [r"^SE$", r"SURESTE"],
        "SO": [r"^SO$", r"SUROESTE"],
    }
    for enum_val, patterns_list in patterns.items():
        for pattern in patterns_list:
            if re.match(pattern, cleaned):
                return enum_val
    return None

def parse_referencia_catastral(value: Any) -> Optional[str]:
    """Valida referencia catastral: 20 caracteres alphanumerics."""
    if not value or not isinstance(value, str):
        return None
    cleaned = value.upper().replace(" ", "").replace("-", "")
    if re.match(r'^[0-9A-Z]{20}$', cleaned):
        return cleaned
    return None

def parse_nif(value: Any) -> Optional[str]:
    """Valida NIF/NIE español: 8 dígitos + 1 letra."""
    if not value or not isinstance(value, str):
        return None
    cleaned = value.upper().replace(" ", "").replace(".", "").replace("-", "")
    if re.match(r'^[0-9]{8}[A-Z]$', cleaned):
        return cleaned
    return None

def parse_direccion(value: Any) -> Optional[str]:
    """Valida dirección: 5–110 caracteres."""
    if not value or not isinstance(value, str):
        return None
    cleaned = value.strip()
    if 5 <= len(cleaned) <= 110:
        return cleaned
    return None

def parse_titular_nombre(value: Any) -> Optional[str]:
    """Valida nombre del titular: 1–70 caracteres, sin dígitos."""
    if not value or not isinstance(value, str):
        return None
    cleaned = value.strip()
    if 1 <= len(cleaned) <= 70 and not any(c.isdigit() for c in cleaned):
        return cleaned
    return None
