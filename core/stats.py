"""
Informe de capas (mejora 4.6): tipo, elementos, superficie, longitud, SRC y tamaño de cada capa del proyecto.

Las superficies y longitudes se miden sobre el elipsoide (en metros reales), aunque la capa esté en grados.
Se calcula antes de crear el proyecto (botón «Informe de capas…»), sobre las capas de origen recortadas «al vuelo»
por la zona de trabajo: coincide con lo que tendrá el proyecto (lo comprueba tests/stats_test.py).
Se puede guardar en PDF, HTML o CSV y copiar al portapapeles.
"""

import datetime
import html
import os

from qgis.core import (
    Qgis,
    QgsCoordinateTransform,
    QgsDistanceArea,
    QgsFeatureRequest,
    QgsGeometry,
    QgsProject,
    QgsProviderRegistry,
    QgsRasterLayer,
    QgsVectorLayer,
)

GEOMETRY_NAMES = {Qgis.GeometryType.Point: 'Puntos', Qgis.GeometryType.Line: 'Líneas', Qgis.GeometryType.Polygon: 'Polígonos'}
DEFAULT_ELLIPSOID = 'EPSG:7030'  #WGS 84 (si el proyecto no tiene elipsoide)


def number(valor, decimales=2):
    """Número en formato español: 1.234,56."""
    texto = f"{valor:,.{decimales}f}"
    return texto.replace(',', '#').replace('.', ',').replace('#', '.')


def human_size(octetos):
    if octetos is None:
        return '—'
    for unidad in ('B', 'KB', 'MB', 'GB'):
        if octetos < 1024 or unidad == 'GB':
            return f"{number(octetos, 0 if unidad == 'B' else 1)} {unidad}"
        octetos /= 1024


def file_size(layer):
    """Tamaño del fichero de la capa (None si no es de fichero)."""
    ruta = QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source()).get('path') or ''
    return os.path.getsize(ruta) if os.path.isfile(ruta) else None


def _measurer(crs, ellipsoid):
    medidor = QgsDistanceArea()
    medidor.setSourceCrs(crs, QgsProject.instance().transformContext())
    medidor.setEllipsoid(ellipsoid if ellipsoid and ellipsoid != 'NONE' else DEFAULT_ELLIPSOID)
    return medidor


def layer_stats(layer, group=(), zone=None, ellipsoid=None, with_size=True):
    """
    Estadísticas de una capa, como diccionario (una fila del informe).
    zone: (geometría, SRC) para calcularlas como si la capa estuviera ya recortada por la zona de trabajo.
    """
    fila = {'nombre': layer.name(), 'grupo': ' / '.join(group), 'tipo': 'Servicio web', 'elementos': None,
            'superficie_ha': None, 'longitud_km': None, 'src': layer.crs().authid() or '—',
            'tamano': file_size(layer) if with_size else None, 'detalle': ''}
    if isinstance(layer, QgsRasterLayer) and layer.providerType() == 'gdal':
        fila['tipo'] = 'Ráster'
        fila['detalle'] = (f"{layer.width()} × {layer.height()} px · píxel {number(layer.rasterUnitsPerPixelX(), 2)} × "
                           f"{number(layer.rasterUnitsPerPixelY(), 2)} · {layer.bandCount()} banda{'s' if layer.bandCount() != 1 else ''}")
        return fila
    if not isinstance(layer, QgsVectorLayer) or layer.providerType() in ('WFS', 'OAPIF', 'arcgisfeatureserver'):
        fila['tamano'] = None
        return fila
    if not layer.isSpatial():
        fila.update(tipo='Tabla', elementos=layer.featureCount())
        return fila
    tipo = layer.geometryType()
    fila['tipo'] = GEOMETRY_NAMES.get(tipo, 'Vectorial')
    medir = layer.crs().isValid()  #Sin SRC no se sabe en qué unidades están las coordenadas: no se mide
    if not medir:
        fila['detalle'] = 'sin SRC: no se miden superficies ni longitudes'
    medidor = _measurer(layer.crs(), ellipsoid)
    peticion = QgsFeatureRequest().setNoAttributes()
    recorte = None
    if zone is not None:
        recorte = QgsGeometry(zone[0])
        if zone[1] != layer.crs():
            recorte.transform(QgsCoordinateTransform(zone[1], layer.crs(), QgsProject.instance()))
        peticion.setFilterRect(recorte.boundingBox())  #Solo se leen los elementos cercanos a la zona
    elementos, superficie, longitud = 0, 0.0, 0.0
    for elemento in layer.getFeatures(peticion):
        geometria = elemento.geometry()
        if geometria.isNull():
            continue
        if recorte is not None:
            # Comprobación normal de QGIS (sin «motor de geometría» aparte: depende de otra geometría
            # y, si Python las libera en mal orden, puede dañar la memoria de QGIS)
            if not recorte.intersects(geometria):
                continue
            if tipo != Qgis.GeometryType.Point:
                geometria = geometria.intersection(recorte)  #Igual que al recortar: solo cuenta la parte de dentro
        elementos += 1
        if not medir:
            continue
        if tipo == Qgis.GeometryType.Polygon:
            superficie += medidor.measureArea(geometria)
        elif tipo == Qgis.GeometryType.Line:
            longitud += medidor.measureLength(geometria)
    fila['elementos'] = elementos
    if medir and tipo == Qgis.GeometryType.Polygon and superficie == superficie:  #(x == x es False si es «nan»)
        fila['superficie_ha'] = superficie / 10000
    elif medir and tipo == Qgis.GeometryType.Line and longitud == longitud:
        fila['longitud_km'] = longitud / 1000
    return fila


def totals(filas):
    """Totales: capas, servicios, elementos, hectáreas de polígonos y kilómetros de líneas."""
    capas = [f for f in filas if f['tipo'] != 'Servicio web']
    return {
        'capas': len(capas),
        'servicios': len(filas) - len(capas),
        'elementos': sum(f['elementos'] or 0 for f in capas),
        'superficie_ha': sum(f['superficie_ha'] or 0 for f in capas),
        'longitud_km': sum(f['longitud_km'] or 0 for f in capas),
    }


ANCHOS = (26, 12, 9, 7, 10, 9, 7, 20)  #% del ancho de la tabla de capas: más sitio para las columnas de texto (caso I08)


def _cortable(texto):
    """Texto escapado para una celda. Sin «nowrap»: con el ancho fijo de cada columna, Qt parte las líneas por los
    espacios (y solo parte una palabra si ella sola no cabe en la columna)."""
    return html.escape(str(texto))


def _version():
    """Versión del plugin (de metadata.txt), para el pie del informe."""
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'metadata.txt'), encoding='utf-8') as f:
            return next((linea.split('=', 1)[1].strip() for linea in f if linea.startswith('version=')), '')
    except OSError:
        return ''


def report_html(titulo, datos, filas, vacias=(), problemas=()):
    """
    Informe completo en HTML: se ve igual en la ventana de QGIS, en el navegador y en el PDF (A4 horizontal).
    datos: lista de (etiqueta, valor) para la cabecera. filas: resultado de layer_stats.
    Pensado para que el PDF se lea bien (fila 4 de la prueba manual, caso I08): la cabecera de la tabla se repite en cada
    página (<thead>) y cada columna tiene un ancho fijo, con más sitio para las de texto (antes el nombre iba en una sola
    línea y dejaba «Detalle» en una tira estrecha). Estilo como el de los informes de Catastral GML Tools.
    """
    e = html.escape
    t = totals(filas)
    celdas = []
    for f in filas:
        medida = (f"{number(f['superficie_ha'])} ha" if f['superficie_ha'] is not None
                  else f"{number(f['longitud_km'], 3)} km" if f['longitud_km'] is not None else '')
        elementos = number(f['elementos'], 0) if f['elementos'] is not None else ''
        tamano = human_size(f['tamano']) if f['tamano'] is not None else ''
        celdas.append(f"<tr><td>{_cortable(f['nombre'])}</td><td>{_cortable(f['grupo'])}</td><td>{e(f['tipo'])}</td>"
                      f"<td class='n'>{elementos}</td><td class='n'>{medida}</td><td class='src'>{e(f['src'])}</td>"
                      f"<td class='n'>{tamano}</td><td class='d'>{_cortable(f['detalle'])}</td></tr>")
    cabecera = ''.join(f"<tr><th width='22%'>{e(k)}</th><td>{_cortable(v)}</td></tr>" for k, v in datos)
    resumen = (f"<b>{t['capas']}</b> capa{'s' if t['capas'] != 1 else ''} · <b>{t['servicios']}</b> servicio"
               f"{'s' if t['servicios'] != 1 else ''} web · <b>{number(t['elementos'], 0)}</b> elementos · "
               f"<b>{number(t['superficie_ha'])}</b> ha de polígonos · <b>{number(t['longitud_km'], 3)}</b> km de líneas")
    columnas = ('Capa', 'Grupo', 'Tipo', 'Elementos', 'Superficie / longitud', 'SRC', 'Tamaño', 'Detalle')
    derecha = {'Elementos', 'Tamaño'}  #Números: alineados a la derecha, como sus celdas
    titulos = ''.join(f"<th width='{a}%' class='{'n' if c in derecha else 't'}'>{e(c)}</th>" for c, a in zip(columnas, ANCHOS))
    sin_datos = (f"<h2>Capas sin datos en la zona de trabajo</h2><p>{_cortable(', '.join(vacias))}</p>" if vacias else '')
    if problemas:  #Lo que no se pudo hacer al crear el proyecto
        sin_datos += "<h2>Problemas</h2><ul>" + ''.join(f"<li>{_cortable(p)}</li>" for p in problemas) + "</ul>"
    version = _version()
    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><title>{e(titulo)}</title>
<style>
body {{ font-family: "Segoe UI", Arial, sans-serif; font-size: 9pt; color: #1d2327; }}
h1 {{ color: #1f6f78; font-size: 15pt; margin: 0 0 6px 0; }}
h2 {{ color: #1f6f78; font-size: 11pt; margin-top: 16px; margin-bottom: 4px; }}
table {{ border-collapse: collapse; }}
th, td {{ border: 1px solid #dee2e6; padding: 3px 5px; text-align: left; vertical-align: top; }}
th {{ background-color: #f1f3f5; }}
table.capas th {{ background-color: #e3eff0; }}
td.n, th.n {{ text-align: right; white-space: nowrap; }}
td.src {{ white-space: nowrap; }}
td.d {{ color: #495057; }}
.resumen {{ background-color: #f1f3f5; padding: 6px 8px; margin-top: 8px; }}
.pie {{ color: #6c757d; font-size: 7.5pt; margin-top: 14px; }}
</style></head><body>
<h1>{e(titulo)}</h1>
<table class="datos" width="100%">{cabecera}</table>
<p class="resumen">{resumen}</p>
<h2>Capas</h2>
<table class="capas" width="100%" cellspacing="0" cellpadding="3">
<thead><tr>{titulos}</tr></thead>
<tbody>{''.join(celdas)}</tbody>
</table>
{sin_datos}
<p class="pie">Generado con ProjectBuilder{' ' + e(version) if version else ''} el {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}.
Superficies y longitudes medidas sobre el elipsoide (metros reales). Las capas guardadas juntas en un GeoPackage no
muestran tamaño propio: cuenta en «Tamaño del proyecto».</p>
</body></html>
"""


COLUMNS = ['Capa', 'Grupo', 'Tipo', 'Elementos', 'Superficie (ha)', 'Longitud (km)', 'SRC', 'Tamaño', 'Detalle']


def _plain(valor, decimales):
    """Número sin separador de miles y con coma decimal (lo que entiende Excel en español)."""
    return '' if valor is None else f"{valor:.{decimales}f}".replace('.', ',')


def _cells(fila):
    return [fila['nombre'], fila['grupo'], fila['tipo'], '' if fila['elementos'] is None else str(fila['elementos']),
            _plain(fila['superficie_ha'], 2), _plain(fila['longitud_km'], 3), fila['src'],
            human_size(fila['tamano']) if fila['tamano'] is not None else '', fila['detalle']]


def rows_text(filas, separador=';'):
    """Tabla de capas como texto: con ';' para un CSV (Excel en español) o con tabuladores para copiar y pegar."""
    lineas = [separador.join(COLUMNS)]
    for fila in filas:
        lineas.append(separador.join(str(c).replace(separador, ' ').replace('\n', ' ') for c in _cells(fila)))
    return '\n'.join(lineas) + '\n'


def rows_html(filas):
    """Tabla de capas en HTML (para pegarla en Word con formato)."""
    e = html.escape
    cabecera = ''.join(f"<th>{e(c)}</th>" for c in COLUMNS)
    cuerpo = ''.join('<tr>' + ''.join(f"<td>{e(str(c))}</td>" for c in _cells(f)) + '</tr>' for f in filas)
    return f"<table border='1' cellspacing='0' cellpadding='3'><tr>{cabecera}</tr>{cuerpo}</table>"


def save_pdf(contenido, path):
    """Guarda el informe (HTML) como PDF en A4 horizontal, con el mismo aspecto que en la ventana."""
    from qgis.PyQt.QtGui import QPageLayout, QPageSize, QTextDocument
    from qgis.PyQt.QtPrintSupport import QPrinter
    impresora = QPrinter()
    impresora.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    impresora.setOutputFileName(path)
    impresora.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    impresora.setPageOrientation(QPageLayout.Orientation.Landscape)
    documento = QTextDocument()
    documento.setHtml(contenido)
    imprimir = getattr(documento, 'print', None) or documento.print_  #Qt6: print · Qt5: print_
    imprimir(impresora)
    if not os.path.isfile(path):
        raise OSError(f"No se pudo crear {path}: comprueba que la carpeta existe, que se puede escribir en ella y que el PDF "
                      "no está abierto")


def save_report(path, contenido, filas):
    """Guarda el informe según la extensión de path: .pdf, .html o .csv (tabla de capas para Excel)."""
    extension = os.path.splitext(path)[1].lower()
    if extension == '.pdf':
        save_pdf(contenido, path)
    elif extension == '.csv':
        with open(path, 'w', encoding='utf-8-sig', newline='') as f:  #utf-8 con BOM: Excel lee bien las tildes
            f.write(rows_text(filas, ';').replace('\n', '\r\n'))
    else:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(contenido)
    return path


def service_row(name, group='Servicios web'):
    """Fila del informe para un servicio web (no tiene elementos ni tamaño)."""
    return {'nombre': name, 'grupo': group, 'tipo': 'Servicio web', 'elementos': None, 'superficie_ha': None,
            'longitud_km': None, 'src': '', 'tamano': None, 'detalle': ''}
