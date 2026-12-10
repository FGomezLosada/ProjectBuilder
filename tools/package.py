"""
Genera el ZIP del plugin listo para subir al repositorio oficial de QGIS (plugins.qgis.org).

Uso (desde la carpeta del proyecto, con cualquier Python 3):
    python tools/package.py

Crea dist/project_builder-<versión>.zip con una carpeta project_builder/ dentro (lo que exige QGIS)
y SOLO los ficheros del plugin: ni pruebas, ni documentación de desarrollo, ni .git, ni __pycache__.
Comprueba además que metadata.txt tiene los campos obligatorios.
"""
import configparser
import json
import os
import subprocess  # nosec B404 (solo para lanzar bandit sobre el propio plugin)
import sys
import zipfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARPETA = 'project_builder'  #Nombre de la carpeta del plugin dentro de QGIS
FICHEROS = ['__init__.py', 'project_builder.py', 'project_builder_dockwidget.py', 'project_builder_dockwidget_base.ui',
            'metadata.txt', 'icon.png', 'icon.svg', 'LICENSE', 'README.md', 'services.json']
CARPETAS = {'core': ('.py',), 'styles': ('.qml',)}  #Subcarpetas incluidas y extensiones admitidas en ellas
OBLIGATORIOS = ['name', 'qgisMinimumVersion', 'description', 'about', 'version', 'author', 'email', 'repository']
LIMITE_MB = 25


def leer_metadata():
    metadata = configparser.ConfigParser(interpolation=None)
    metadata.read(os.path.join(RAIZ, 'metadata.txt'), encoding='utf-8')
    general = metadata['general']
    faltan = [campo for campo in OBLIGATORIOS if not general.get(campo, '').strip()]
    if faltan:
        sys.exit(f"Faltan campos obligatorios en metadata.txt: {', '.join(faltan)}")
    return general


def ficheros():
    """Lista de (ruta en disco, ruta dentro del ZIP)."""
    lista = []
    for nombre in FICHEROS:
        ruta = os.path.join(RAIZ, nombre)
        if not os.path.isfile(ruta):
            sys.exit(f"Falta el fichero {nombre}")
        lista.append((ruta, f"{CARPETA}/{nombre}"))
    for carpeta, extensiones in CARPETAS.items():
        for actual, subcarpetas, nombres in os.walk(os.path.join(RAIZ, carpeta)):
            subcarpetas[:] = [s for s in subcarpetas if not s.startswith(('.', '__'))]  #Fuera __pycache__ y ocultas
            for nombre in sorted(nombres):
                if nombre.lower().endswith(extensiones):
                    ruta = os.path.join(actual, nombre)
                    lista.append((ruta, f"{CARPETA}/" + os.path.relpath(ruta, RAIZ).replace(os.sep, '/')))
    return lista


def _python():
    """
    El intérprete de Python con el que lanzar Bandit, o None. Dentro de QGIS, sys.executable es el propio QGIS (lanzarlo
    abre otra ventana de QGIS): solo se usa si de verdad es un python.
    """
    nombre = os.path.basename(sys.executable or '').lower()
    return sys.executable if nombre.startswith('python') else None


def revisar_seguridad():
    """
    Pasa Bandit a los .py del ZIP, como hace plugins.qgis.org al subirlo. Allí CUALQUIER aviso de Bandit, aunque sea de
    gravedad baja (p. ej. «try/except/pass»), bloquea la versión (pasó con la 1.0.3): aquí también se para el empaquetado.
    """
    codigo = [ruta for ruta, _ in ficheros() if ruta.endswith('.py')]
    python = _python()
    if python is None:
        print("AVISO: no se ha pasado Bandit (este script se ha lanzado desde QGIS y no desde Python). Lánzalo con "
              "«python tools/package.py», o pasa Bandit antes de subir el ZIP")
        return
    try:
        salida = subprocess.run([python, '-m', 'bandit', '-q', '-f', 'json', *codigo],  # nosec B603
                                capture_output=True, text=True, check=False, timeout=120)
        resultado = json.loads(salida.stdout or '{}')
    except (OSError, ValueError, subprocess.TimeoutExpired):
        resultado = None
    if not resultado or 'results' not in resultado:
        print("AVISO: no se ha podido pasar Bandit (pip install bandit). Compruébalo antes de subir el ZIP: "
              "plugins.qgis.org bloquea la versión con cualquier aviso de Bandit")
        return
    avisos = [f"{os.path.relpath(r['filename'], RAIZ)}:{r['line_number']} {r['test_id']} {r['issue_text']}"
              for r in resultado['results']]
    if avisos:
        sys.exit("Bandit encuentra avisos que bloquearían el plugin en plugins.qgis.org:\n  " + "\n  ".join(avisos))
    print(f"Bandit: ningún aviso en {len(codigo)} ficheros .py")


def main():
    general = leer_metadata()
    revisar_seguridad()
    version = general['version'].strip()
    etiqueta = os.environ.get('GITHUB_REF_NAME', '')  #En GitHub Actions: la etiqueta que lanza la publicación
    if etiqueta.startswith('v') and etiqueta[1:] != version:
        sys.exit(f"La etiqueta {etiqueta} no coincide con version={version} de metadata.txt")
    os.makedirs(os.path.join(RAIZ, 'dist'), exist_ok=True)
    destino = os.path.join(RAIZ, 'dist', f"{CARPETA}-{version}.zip")
    with zipfile.ZipFile(destino, 'w', zipfile.ZIP_DEFLATED) as zip_:
        for ruta, dentro in ficheros():
            zip_.write(ruta, dentro)
    megas = os.path.getsize(destino) / 1024 / 1024
    if megas > LIMITE_MB:
        sys.exit(f"El ZIP ocupa {megas:.1f} MB: el límite del repositorio de QGIS es {LIMITE_MB} MB")
    print(f"Creado {destino} ({megas * 1024:.0f} KB, {len(ficheros())} ficheros)")


if __name__ == '__main__':
    main()
