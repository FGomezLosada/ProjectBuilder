"""
Lectura de la respuesta GetCapabilities de un servicio WMS, WMTS o WFS (sin interfaz ni red).

Recibe el XML que devuelve el servidor y devuelve la lista de capas que ofrece, con lo necesario
para cargarlas en QGIS. Al ser Python puro se puede probar sin QGIS.
"""

import re
from xml.etree import ElementTree as ET  # nosec B405 - solo se lee lo que pasa _leer_xml (sin entidades)


CAPABILITIES = ('WMS_Capabilities', 'WMT_MS_Capabilities', 'Capabilities', 'WFS_Capabilities')  #Respuestas válidas


def _tag(el):
    return el.tag.split('}')[-1]  #Nombre de la etiqueta sin el espacio de nombres (wms:Layer -> Layer)


def _child_text(el, *names):
    for c in el:
        if _tag(c) in names and (c.text or '').strip():
            return c.text.strip()
    return ''


def _children(el, name):
    return [c for c in el if _tag(c) == name]


class XmlInseguro(ET.ParseError):
    """La respuesta define entidades XML (lo que usan los ataques «XML bomba» o para leer ficheros del equipo)."""


DOCTYPE = re.compile(rb'<!DOCTYPE[^>\[]*(\[[^\]]*\])?\s*>', re.IGNORECASE)


def _leer_xml(data):
    """
    Lee la respuesta de un servidor, que no es de fiar. Se rechaza si define entidades (<!ENTITY>): un servidor manipulado
    podría colgar QGIS con un «XML bomba» o intentar leer ficheros del equipo. La declaración <!DOCTYPE> sin entidades,
    habitual en los WMS 1.1.1, se quita y la respuesta se lee normalmente.
    """
    if isinstance(data, str):
        data = data.encode('utf-8')
    data = bytes(data or b'')
    if re.search(rb'<!ENTITY', data, re.IGNORECASE):
        raise XmlInseguro('entidades XML')
    return ET.fromstring(DOCTYPE.sub(b'', data, count=1))  # nosec B314 - sin entidades (comprobado arriba)


def detect_type(data, default='wms'):
    """Tipo de servicio según la respuesta (una conexión "WMS" de QGIS puede ser en realidad WMTS)."""
    try:
        root = _leer_xml(data)
    except ET.ParseError:
        return default
    tag = _tag(root)
    if tag == 'WFS_Capabilities':
        return 'wfs'
    if tag == 'Capabilities' and any(_tag(c) == 'Contents' for c in root):
        return 'wmts'
    if tag in ('WMS_Capabilities', 'WMT_MS_Capabilities'):
        return 'wms'
    return default


def parse_capabilities(data, service_type):
    """
    Devuelve una lista de diccionarios {'layer', 'title', 'crs', 'format', 'style', 'tilematrixset'}.
    service_type: 'wms', 'wmts' o 'wfs'. Lanza ValueError si el XML no es válido o es un error del servidor.
    """
    try:
        root = _leer_xml(data)
    except XmlInseguro as e:
        raise ValueError("El servidor ha devuelto una respuesta con definiciones internas (entidades XML) que el plugin no "
                         "lee por seguridad. Revisa la dirección de la conexión o avisa al responsable del servicio") from e
    except ET.ParseError as e:
        raise ValueError(f"El servidor no ha devuelto la lista de capas ({'respuesta vacía' if not data else 'respuesta no válida'}). "
                         "Prueba más tarde o revisa la dirección de la conexión") from e
    if _tag(root) in ('ServiceExceptionReport', 'ExceptionReport'):
        texto = ' '.join(t.strip() for t in root.itertext() if t.strip())[:200]
        raise ValueError(f"El servidor ha devuelto un error ({texto}). Prueba más tarde o revisa la dirección de la conexión")
    if _tag(root) not in CAPABILITIES:
        raise ValueError("Esa dirección no es la de un servicio WMS, WMTS o WFS (responde otra cosa, p. ej. una página web). "
                         "Prueba más tarde o revisa la dirección de la conexión")
    if service_type == 'wfs':
        return _parse_wfs(root)
    if service_type == 'wmts':
        return _parse_wmts(root)
    return _parse_wms(root)


def _parse_wms(root):
    capas = []

    def recorrer(layer, crs_heredados, formato):
        crs = crs_heredados + [c.text.strip() for c in layer if _tag(c) in ('CRS', 'SRS') and c.text]
        nombre = _child_text(layer, 'Name')
        if nombre:  #Las capas sin nombre son solo "carpetas" del servicio: no se pueden pedir
            capas.append({'layer': nombre, 'title': _child_text(layer, 'Title') or nombre,
                          'crs': crs, 'format': formato, 'style': '', 'tilematrixset': ''})
        for hija in _children(layer, 'Layer'):
            recorrer(hija, crs, formato)

    formatos = [f.text for f in root.iter() if _tag(f) == 'Format' and f.text and f.text.startswith('image/')]
    formato = 'image/png' if 'image/png' in formatos else (formatos[0] if formatos else 'image/png')
    for capability in root.iter():
        if _tag(capability) == 'Capability':
            for layer in _children(capability, 'Layer'):
                recorrer(layer, [], formato)
            break
    return capas


def normalize_crs(texto):
    """
    SRC de un GetCapabilities en la forma que entiende QGIS: 'urn:ogc:def:crs:EPSG::25830',
    'http://www.opengis.net/def/crs/EPSG/0/25830' o 'EPSG:25830' -> 'EPSG:25830'; CRS84 -> 'EPSG:4326'.
    """
    texto = (texto or '').strip()
    if 'CRS84' in texto.upper():
        return 'EPSG:4326'
    if 'EPSG' in texto.upper():
        numeros = re.findall(r'\d+', texto.upper().split('EPSG', 1)[1])
        if numeros:
            return f"EPSG:{numeros[-1]}"
    return texto


def _parse_wmts(root):
    capas = []
    for contents in root.iter():
        if _tag(contents) != 'Contents':
            continue
        # SRC de cada conjunto de teselas: su nombre no tiene por qué ser un SRC («UTM30N», «default028mm»...)
        src_matrices = {}
        for tms in _children(contents, 'TileMatrixSet'):
            identificador, soportado = _child_text(tms, 'Identifier'), _child_text(tms, 'SupportedCRS')
            if identificador and soportado:
                src_matrices[identificador] = normalize_crs(soportado)
        for layer in _children(contents, 'Layer'):
            formatos = [c.text for c in layer if _tag(c) == 'Format' and c.text]
            estilos = [_child_text(s, 'Identifier') for s in _children(layer, 'Style')]
            matrices = [_child_text(link, 'TileMatrixSet') for link in _children(layer, 'TileMatrixSetLink')]
            elegida = next((m for m in matrices if 'Google' in m or '3857' in m), matrices[0] if matrices else '')
            capas.append({'layer': _child_text(layer, 'Identifier'), 'title': _child_text(layer, 'Title') or _child_text(layer, 'Identifier'),
                          'crs': [src_matrices[elegida]] if elegida in src_matrices else [],
                          'format': 'image/png' if 'image/png' in formatos else (formatos[0] if formatos else 'image/png'),
                          'style': estilos[0] if estilos else 'default',
                          'tilematrixset': elegida})
        break
    return capas


def _parse_wfs(root):
    capas = []
    for ft in root.iter():
        if _tag(ft) == 'FeatureType':
            nombre = _child_text(ft, 'Name')
            if nombre:
                crs = _child_text(ft, 'DefaultCRS', 'DefaultSRS', 'SRS')
                capas.append({'layer': nombre, 'title': _child_text(ft, 'Title') or nombre,
                              'crs': [crs] if crs else [], 'format': '', 'style': '', 'tilematrixset': ''})
    return capas
