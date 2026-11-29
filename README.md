# Automatización y Procesamiento de Imágenes para Manejo de Datos

Repositorio de utilidades en Python orientadas al **manejo, validación, extracción y presentación de información a partir de imágenes**. Reúne scripts independientes pensados para automatizar tareas repetitivas en flujos de trabajo de datos y documentación.

## Contenido del repositorio

### 1. Validación y consolidación de imágenes (`deduplicar_imagenes/`)
Compara imágenes por su **hash SHA-256** (verificando contenido exacto aunque cambien los nombres de archivo) para detectar duplicados, identificar faltantes entre carpetas y consolidar archivos únicos.
- `copiar_faltantes.py`: copia hacia una carpeta `faltantes` las imágenes presentes en una segunda carpeta que no existen en la primera.
- `unificar_imagenes.py`: reúne las imágenes únicas de ambas carpetas en una carpeta consolidada, evitando sobrescrituras ante nombres repetidos en distintas subrutas.
- Documentación: `docs/LEEME_copiar_faltantes.txt` y `docs/LEEME_unificar_imagenes.txt`.

### 2. Inserción de fotografías en Excel por código (`reporte_excel_fotos/`)
Cruza registros tabulares con archivos de imagen por mes e identificador, redimensiona las fotografías manteniendo proporción e inserta las imágenes en la hoja de cálculo ajustando filas y columnas.
- `AGREGAR_FOTOS.py`: procesa las hojas configuradas, inserta las imágenes en la columna definida y lista los registros sin coincidencia o sin ID.
- Documentación: `docs/LEEME_AGREGAR_FOTOS.txt`.

### 3. Extracción de datos de recibos con OCR (`ocr_recibos/`)
Aplica reconocimiento óptico de caracteres (OCR) sobre imágenes de recibos para leer su contenido y estructurar información útil para análisis o registro de datos.
- `extraer_recibos.py`: procesa imágenes de recibos y genera la salida extraída.
- Documentación: `docs/LEEME_ocr_recibos.txt`.

## Estructura del repositorio

```text
automatizacion-imagenes-datos/
├── deduplicar_imagenes/
│   ├── copiar_faltantes.py
│   └── unificar_imagenes.py
├── reporte_excel_fotos/
│   └── AGREGAR_FOTOS.py
├── ocr_recibos/
│   └── extraer_recibos.py
├── docs/
│   ├── LEEME_copiar_faltantes.txt
│   ├── LEEME_unificar_imagenes.txt
│   ├── LEEME_AGREGAR_FOTOS.txt
│   └── LEEME_ocr_recibos.txt
├── .gitignore
├── requirements.txt
└── README.md