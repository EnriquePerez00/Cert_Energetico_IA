"""Tests E2E para Fases 1, 2 y 3 del pipeline CAD/BIM/Mediciones/GML:
- Fase 1: Extracción nativa .ifc, .dxf, .dwg (fallback seguro), .bc3 y .gml.
- Fase 2: Mapeo a zonas_termicas + cerramientos, U ponderada y puente HULC/CYPETHERM para edificios enteros.
- Fase 3: Auditoría cruzada CAD/BIM vs superficie, límites CTE DB-HE1 y alcance unidad vs edificio.
"""

from __future__ import annotations

from pathlib import Path

from core.models.expediente import (
    CerramientoEnvolvente,
    Expediente,
    FamiliaEdificacion,
    TipoDocumento,
    ZonaTermica,
)
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.consistency_auditor import ConsistencyAuditorAgent
from core.swarm.document_intake import DocumentIntakeAgent
from core.swarm.technical_calc import TechnicalCalcAgent


SAMPLE_IFC = b"""ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('ViewDefinition [CoordinationView]'),'2;1');
FILE_NAME('edificio_eixample.ifc','2026-12-07T18:00:00',('Arquitecto'),('Estudio'),'IfcOpenShell','Revit','');
FILE_SCHEMA(('IFC4'));
ENDSEC;
DATA;
#1=IFCSITE('0001',$,'Parcela Eixample',$,$,$,$,$,.ELEMENT.,(41,23,15,0),(2,9,10,0),0.,$,$);
#2=IFCPOSTALADDRESS($,$,$,$,('Av. Josep Tarradellas 97'),$,'Barcelona',$,'08029','ES');
#3=IFCBUILDINGSTOREY('0002',$,'Planta Baja',$,$,$,$,$,.ELEMENT.,0.0);
#4=IFCBUILDINGSTOREY('0003',$,'Planta 1',$,$,$,$,$,.ELEMENT.,3.0);
#5=IFCZONE('0004',$,'Vivienda 1',$,$);
#6=IFCZONE('0005',$,'Vivienda 2',$,$);
#7=IFCSPACE('0006',$,'Salon Comedor 32 m2',$,$,$,$,$,.ELEMENT.,.INTERNAL.,$);
#8=IFCSPACE('0007',$,'Dormitorio Principal 18 m2',$,$,$,$,$,.ELEMENT.,.INTERNAL.,$);
#9=IFCSPACE('0008',$,'Terraza 12 m2',$,$,$,$,$,.ELEMENT.,.EXTERNAL.,$);
#10=IFCDIRECTION((0.0,1.0));
#11=IFCWALLSTANDARDCASE('0009',$,'Fachada Principal',$,$,$,$,$);
#12=IFCROOF('0010',$,'Cubierta Plana',$,$,$,$,$);
#13=IFCWINDOW('0011',$,'Ventana RPT',$,$,$,$,$);
#14=IFCPROPERTYSINGLEVALUE('ThermalTransmittance',$,IFCTHERMALTRANSMITTANCEMEASURE(0.38),$);
#15=IFCPROPERTYSINGLEVALUE('ThermalTransmittance',$,IFCTHERMALTRANSMITTANCEMEASURE(1.65),$);
#16=IFCPROPERTYSINGLEVALUE('SolarHeatGainCoefficient',$,IFCNORMALISEDRATIOMEASURE(0.45),$);
#17=IFCPROPERTYSINGLEVALUE('NetHeight',$,IFCLENGTHMEASURE(2.75),$);
#18=IFCHEATPUMP('0012',$,'Aerotermia Mitsubishi Ecodan',$,$,$,$,$);
ENDSEC;
END-ISO-10303-21;
"""

SAMPLE_DXF = b"""0
SECTION
2
HEADER
9
$INSUNITS
70
6
0
ENDSEC
0
SECTION
2
ENTITIES
0
LWPOLYLINE
8
ESTANCIAS_SUPERFICIES
70
1
10
0.0
20
0.0
10
10.0
20
0.0
10
10.0
20
11.0
10
0.0
20
11.0
0
LWPOLYLINE
8
TERRAZA_EXTERIOR
70
1
10
0.0
20
0.0
10
5.0
20
0.0
10
5.0
20
2.0
10
0.0
20
2.0
0
INSERT
2
FLECHA_NORTE
50
180.0
0
INSERT
2
VENTANA_120x140
50
0.0
0
TEXT
1
PROYECTO REFORMA PISO EIXAMPLE - BARCELONA - ALTURA LIBRE: 2.80 m
0
ENDSEC
0
EOF
"""

SAMPLE_BC3 = """~V|FIEBDC-3/2020|CYPE|
~C|FACH01|m2|Fachada SATE con lana mineral 80 mm y U=0,35 W/m2K|120.50|
~T|FACH01|Sistema SATE exterior con aislamiento térmico lana mineral 80 mm, transmitancia térmica U=0.35 W/m2K.|
~C|CARP01|m2|Ventana aluminio RPT doble vidrio bajo emisivo U=1,60 W/m2K g=0,42|340.00|
~C|CLIM01|ud|Aerotermia aire-agua 12 kW SCOP=4,2 para calefacción y ACS obra nueva|6800.00|
""".encode("cp1252")

SAMPLE_GML = b"""<?xml version="1.0" encoding="UTF-8"?>
<FeatureCollection xmlns:bu="http://inspire.ec.europa.eu/schemas/bu-core2d/4.0">
  <bu:Building>
    <bu:reference>8516509DF2881F0086HE</bu:reference>
    <bu:numberOfFloorsAboveGround>6</bu:numberOfFloorsAboveGround>
    <bu:numberOfDwellings>12</bu:numberOfDwellings>
    <bu:currentUse>1_residential</bu:currentUse>
    <bu:dateOfConstruction><bu:beginning>1974-01-01</bu:beginning></bu:dateOfConstruction>
    <bu:officialArea><bu:value>1420.5</bu:value></bu:officialArea>
  </bu:Building>
</FeatureCollection>
"""


def test_phase1_ifc_ingestion_maps_zones_envelope_mep(tmp_path: Path):
    store = SQLiteCaseStore(data_dir=tmp_path)
    agent = DocumentIntakeAgent(store=store, allow_catastro_network=False)
    exp = Expediente()

    res = agent.ingest(
        exp,
        filename="edificio_eixample.ifc",
        content_bytes=SAMPLE_IFC,
        mime_type="application/octet-stream",
        file_path=str(tmp_path / "edificio_eixample.ifc"),
    )
    assert res.documento.doc_type == TipoDocumento.PLANO
    assert exp.inmueble.direccion == "Av. Josep Tarradellas 97"
    assert exp.inmueble.codigo_postal == "08029"
    assert exp.inmueble.plantas_sobre_rasante == 2
    assert exp.inmueble.numero_viviendas == 2
    assert exp.inmueble.altura_libre_m == 2.75
    # Solo suma espacios acondicionados (32 + 18 = 50 m2), excluyendo terraza (12 m2)
    assert exp.inmueble.superficie_util_m2 == 50.0
    assert len(exp.inmueble.zonas_termicas) == 3
    assert len(exp.inmueble.cerramientos) == 3
    assert any(eq.tipo_equipo == "aerotermia" for eq in exp.inmueble.equipos_termicos)


def test_phase1_dxf_and_dwg_fallback(tmp_path: Path):
    store = SQLiteCaseStore(data_dir=tmp_path)
    agent = DocumentIntakeAgent(store=store, allow_catastro_network=False)
    exp = Expediente()

    agent.ingest(
        exp,
        filename="planta_piso.dxf",
        content_bytes=SAMPLE_DXF,
        mime_type="application/dxf",
        file_path=str(tmp_path / "planta_piso.dxf"),
    )
    # 10x11 = 110 m2 acondicionados (la capa TERRAZA_EXTERIOR queda excluida de capas habitables)
    assert exp.inmueble.superficie_util_m2 == 110.0
    assert exp.inmueble.orientacion == "S"
    assert exp.inmueble.altura_libre_m == 2.8
    assert len(exp.inmueble.zonas_termicas) == 1

    # DWG binario sin conversor no debe inyectar falsos positivos
    exp_dwg = Expediente()
    agent.ingest(
        exp_dwg,
        filename="plano_edificio.dwg",
        content_bytes=b"AC1032...ite...pvc...lg...glp...",
        mime_type="application/acad",
        file_path=str(tmp_path / "plano_edificio.dwg"),
    )
    assert exp_dwg.inmueble.motivo_solicitud is None
    assert exp_dwg.inmueble.tipo_ventanas is None
    assert exp_dwg.inmueble.equipos_termicos == []
    assert any("AC1032" in n for n in exp_dwg.documentos[0].notes)


def test_phase1_bc3_and_gml_ingestion(tmp_path: Path):
    store = SQLiteCaseStore(data_dir=tmp_path)
    agent = DocumentIntakeAgent(store=store, allow_catastro_network=False)
    exp = Expediente()

    agent.ingest(
        exp,
        filename="mediciones_obra.bc3",
        content_bytes=SAMPLE_BC3,
        mime_type="text/plain",
        file_path=str(tmp_path / "mediciones_obra.bc3"),
    )
    assert exp.inmueble.motivo_solicitud == "obra_nueva"
    assert any(c.tipo == "fachada" and c.transmitancia_u_w_m2k == 0.35 for c in exp.inmueble.cerramientos)
    assert any(c.tipo == "hueco" and c.factor_solar_g == 0.42 for c in exp.inmueble.cerramientos)
    assert any(eq.tipo_equipo == "aerotermia" and eq.cop_scop == 4.2 for eq in exp.inmueble.equipos_termicos)

    agent.ingest(
        exp,
        filename="parcela_catastro.gml",
        content_bytes=SAMPLE_GML,
        mime_type="application/gml+xml",
        file_path=str(tmp_path / "parcela_catastro.gml"),
    )
    assert exp.inmueble.referencia_catastral == "8516509DF2881F0086HE"
    assert exp.inmueble.plantas_sobre_rasante == 6
    assert exp.inmueble.numero_viviendas == 12
    assert exp.inmueble.objeto_registral == "edificio"
    assert exp.inmueble.anio_construccion == 1974
    assert exp.inmueble.superficie_construida_m2 == 1420.5


def test_phase2_whole_building_selects_hulc_bridge_and_measured_u():
    exp = Expediente(familia=FamiliaEdificacion.B_OBRA_NUEVA)
    exp.inmueble.municipio = "Barcelona"
    exp.inmueble.superficie_util_m2 = 950.0
    exp.inmueble.objeto_registral = "edificio"
    exp.inmueble.numero_viviendas = 8
    exp.inmueble.zonas_termicas = [
        ZonaTermica(nombre="Vivienda 1", superficie_util_m2=110.0, acondicionada=True),
        ZonaTermica(nombre="Vivienda 2", superficie_util_m2=115.0, acondicionada=True),
    ]
    exp.inmueble.cerramientos = [
        CerramientoEnvolvente(nombre="Fachada SATE", tipo="fachada", superficie_m2=420.0, transmitancia_u_w_m2k=0.35),
        CerramientoEnvolvente(nombre="Ventanas RPT", tipo="hueco", superficie_m2=95.0, transmitancia_u_w_m2k=1.60, factor_solar_g=0.42),
    ]

    calc = TechnicalCalcAgent()
    out = calc.run(exp)
    assert "HULC" in exp.borrador_tecnico.software_target
    assert out.borrador_tecnico.estimated_rating in ("A", "B", "C")


def test_phase3_cross_audit_detects_cte_he1_and_scope_and_surface_diff():
    exp = Expediente(familia=FamiliaEdificacion.B_OBRA_NUEVA)
    exp.inmueble.municipio = "Barcelona"
    exp.inmueble.superficie_util_m2 = 120.0
    exp.inmueble.objeto_registral = "unidad"
    exp.inmueble.numero_viviendas = 6
    exp.inmueble.zonas_termicas = [
        ZonaTermica(nombre="Zona A", superficie_util_m2=80.0, acondicionada=True),
        ZonaTermica(nombre="Zona B", superficie_util_m2=70.0, acondicionada=True),
    ]
    # Fachada U=0.85 supera límite CTE DB-HE1 Zona C2 (0.49 W/m2K)
    exp.inmueble.cerramientos = [
        CerramientoEnvolvente(nombre="Fachada sin SATE", tipo="fachada", transmitancia_u_w_m2k=0.85),
    ]

    auditor = ConsistencyAuditorAgent()
    res = auditor.run(exp)
    ids = {h.id for h in res.hallazgos}
    assert "AUD-CAD-BIM-SURF-DIFF" in ids
    assert "AUD-CTE-HE1-U-LIMIT" in ids
    assert "AUD-BUILDING-MULTIUNIT-SCOPE" in ids
