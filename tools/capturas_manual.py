"""
Rehace las capturas del manual (docs/manual/*.png) y del README (docs/captura_*.png) con el panel REAL de ProjectBuilder,
tal como está en esta carpeta de desarrollo, dentro del QGIS abierto.

Uso: en QGIS, con un proyecto vacío, Complementos → Consola de Python → Mostrar editor → abrir este fichero → Ejecutar.
Crea temporalmente C:\\Datos (copia de tests\\data) y C:\\Proyectos\\Urbanismo (el proyecto de ejemplo) y los borra al
terminar si no existían. En la captura del menú de bases de datos no salen tus conexiones reales: una de ejemplo por tipo.
"""
import gc
import importlib.util
import os
import shutil
import sys

import qgis.utils
from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, QRect, Qt
from qgis.PyQt.QtWidgets import QLabel, QTextBrowser, QToolTip

R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if '__file__' in globals() else \
    r"C:\Users\Usuario\Documents\dev\ProjectBuilder"
DATOS = r"C:\Datos"
DESTINO = r"C:\Proyectos\Urbanismo"
MANUAL = os.path.join(R, 'docs', 'manual')
LOG = []


def eventos(n=15):
    for _ in range(n):
        QCoreApplication.processEvents()


def guardar(pixmap, nombre, carpeta=MANUAL):
    pixmap.save(os.path.join(carpeta, nombre), 'PNG')
    LOG.append(f"{nombre} {pixmap.width()}x{pixmap.height()}")


def items(item):
    for i in range(item.childCount()):
        yield item.child(i)
        yield from items(item.child(i))


def main():
    for k in [k for k in sys.modules if k.startswith('pb_dev')]:
        del sys.modules[k]
    spec = importlib.util.spec_from_file_location('pb_dev', os.path.join(R, '__init__.py'), submodule_search_locations=[R])
    modulo = importlib.util.module_from_spec(spec)
    sys.modules['pb_dev'] = modulo
    spec.loader.exec_module(modulo)
    import pb_dev.core.database as db
    import pb_dev.core.stats as stats
    import pb_dev.project_builder_dockwidget as dk

    Clase = dk.ProjectBuilderDockWidget
    Clase.start_health_check = lambda self, force=False: None  #Sin revisar los servicios por internet
    conexiones = db.connections
    db.connections = lambda: ([(p, n) for p, n in conexiones() if p == 'postgres'][:1]
                              + [(p, 'ejemplo.gpkg') for p, n in conexiones() if n.lower().endswith('.gpkg')][:1])

    creadas = [c for c in (DATOS, os.path.dirname(DESTINO)) if not os.path.exists(c)]
    for sub in ('vectorial', 'raster'):
        shutil.rmtree(os.path.join(DATOS, sub), ignore_errors=True)
        shutil.copytree(os.path.join(R, 'tests', 'data', sub), os.path.join(DATOS, sub))
    shutil.rmtree(DESTINO, ignore_errors=True)
    zona = QgsVectorLayer('Polygon?crs=EPSG:4326', 'zona_estudio', 'memory')
    f = QgsFeature()
    f.setGeometry(QgsGeometry.fromWkt('POLYGON((-3.895 36.735,-3.845 36.735,-3.845 36.770,-3.895 36.770,-3.895 36.735))'))
    zona.dataProvider().addFeatures([f])
    QgsProject.instance().addMapLayer(zona)
    try:
        dw = Clase(qgis.utils.iface)
        dw.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)  #Se dibuja sin aparecer en pantalla
        dw.show()
        dw.resize(430, 1300)
        eventos()
        dw.add_source_folder(os.path.join(DATOS, 'vectorial'))
        dw.add_source_folder(os.path.join(DATOS, 'raster'))
        raiz = dw.treeWidget.invisibleRootItem()
        for it in list(items(raiz)):
            if it.text(0) == 'vectorial' and it.parent() is None:
                it.setCheckState(0, Qt.CheckState.Checked)
            if it.text(0) == 'mdt_4326.tif':
                it.setCheckState(0, Qt.CheckState.Checked)
            if it.text(0) in ('multicapa.gpkg', 'subcarpeta'):
                it.setExpanded(False)
        dw.addWMS.setChecked(True)
        for it in list(items(dw.servicesTree.invisibleRootItem())):
            if it.text(0) in ('Mapa base IGN', 'Ortofoto PNOA máxima actualidad'):
                it.setCheckState(0, Qt.CheckState.Checked)
                p = it.parent()
                while p is not None:
                    p.setExpanded(True)
                    p = p.parent()
        dw.groupZone.setChecked(True)
        dw.zoneByLayer.setChecked(True)
        dw.zoneLayer.setLayer(zona)
        dw.zoneMargin.setValue(250)
        dw.zoneAddLayer.setChecked(True)
        dw.nameProject.setText('Plan_urbanismo')
        dw.pathFolderProject.setText(DESTINO)
        dw.selectProjection.setCrs(QgsCoordinateReferenceSystem('EPSG:25830'))
        dw.update_summary()
        eventos(30)

        alto = dw.scrollArea.widget().sizeHint().height() + 170  #Panel entero, sin barra de desplazamiento
        dw.resize(430, alto)
        eventos(30)
        dw.servicesTree.scrollToTop()
        guardar(dw.widget().grab(), 'panel_completo.png')
        for nombre, widget in (('seccion_capas.png', dw.groupLayers), ('seccion_servicios.png', dw.addWMS),
                               ('seccion_zona.png', dw.groupZone), ('seccion_proyecto.png', dw.groupProject)):
            guardar(widget.grab(), nombre)
        guardar(dw.widget().grab(QRect(0, 0, dw.widget().width(), dw.configCombo.geometry().bottom() + 8)),
                'barra_configuracion.png')
        menu = dw.shareConfigButton.menu()
        menu.adjustSize()
        guardar(menu.grab(), 'menu_compartir.png')
        dw.fill_database_menu()
        menu = dw.addDatabaseButton.menu()
        menu.adjustSize()
        guardar(menu.grab(), 'menu_bases_datos.png')
        capa = [it for it in items(raiz) if it.text(0) == 'zonas_4326.shp'][0]
        menu = dw.tree_menu(capa)
        menu.adjustSize()
        guardar(menu.grab(), 'menu_capa.png')
        consejo = QLabel(dw.item_info(capa))  #El recuadro que sale al pasar el ratón
        consejo.setPalette(QToolTip.palette())
        consejo.setAutoFillBackground(True)
        consejo.setStyleSheet('QLabel { border: 1px solid #767676; padding: 2px 3px; }')
        consejo.setFont(QToolTip.font())
        consejo.adjustSize()
        guardar(consejo.grab(), 'informacion_capa.png')

        filas = dw.preview_rows()
        datos = dw._report_header()
        if getattr(dw, 'zone_area_ha', None) is not None:
            datos.append(("Superficie de la zona", f"{stats.number(dw.zone_area_ha)} ha"))
        visor = QTextBrowser()
        visor.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        visor.resize(900, 560)
        visor.show()
        visor.setHtml(stats.report_html("Informe de capas · Plan_urbanismo", datos, filas))
        eventos()
        guardar(visor.grab(), 'informe_capas.png')

        dw.last_result = None
        dw.create_project(background=False)
        eventos(40)
        if not dw.last_result:
            raise RuntimeError(f"No se ha creado el proyecto de ejemplo: {[i.text() for i in dw.messageBar.items()]}")
        dw.resize(430, alto + dw.messageBar.sizeHint().height() + 20)
        eventos(30)
        arriba = dw.messageBar.mapTo(dw.widget(), dw.messageBar.rect().topLeft()).y() - 4
        guardar(dw.widget().grab(QRect(0, arriba, dw.widget().width(), dw.widget().height() - arriba)), 'resultado.png')
        guardar(dw.widget().grab(), 'captura_panel.png', os.path.join(R, 'docs'))
        contenido, _filas = dw.final_report()
        visor.setHtml(contenido)
        eventos()
        guardar(visor.grab(), 'informe_final.png')
        guardar(visor.grab(), 'captura_informe.png', os.path.join(R, 'docs'))
        visor.deleteLater()
        consejo.deleteLater()
        dw.hide()
        dw.deleteLater()
    finally:
        QgsProject.instance().removeAllMapLayers()
        QgsProject.instance().clear()
        eventos(30)
        gc.collect()
        for carpeta in creadas:
            shutil.rmtree(carpeta, ignore_errors=True)
    print("\n".join(LOG))


main()
