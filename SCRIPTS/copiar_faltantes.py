import hashlib
import shutil
from pathlib import Path

EXTENSIONES_IMAGEN = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff"}


def calcular_sha256(ruta_archivo: Path, bloque_tamano: int = 65536) -> str:
    """Calcula el hash SHA-256 leyendo el archivo en bloques."""
    hasher = hashlib.sha256()
    with ruta_archivo.open("rb") as f:
        while bloque := f.read(bloque_tamano):
            hasher.update(bloque)
    return hasher.hexdigest()


def obtener_hashes_carpeta(carpeta: Path, recursivo: bool = True) -> dict[str, list[Path]]:
    """Devuelve {hash_sha256: [rutas_de_archivos]} para las imágenes de la carpeta."""
    if not carpeta.exists() or not carpeta.is_dir():
        raise FileNotFoundError(f"La carpeta no existe o no es válida: {carpeta}")

    patron = "**/*" if recursivo else "*"
    indice: dict[str, list[Path]] = {}

    for ruta in carpeta.glob(patron):
        if ruta.is_file() and ruta.suffix.lower() in EXTENSIONES_IMAGEN:
            digest = calcular_sha256(ruta)
            indice.setdefault(digest, []).append(ruta)

    return indice


def copiar_faltantes_carpeta2(
    carpeta_1: str,
    carpeta_2: str,
    carpeta_faltantes: str,
    recursivo: bool = True,
) -> None:
    dir_1 = Path(carpeta_1)
    dir_2 = Path(carpeta_2)
    dir_faltantes = Path(carpeta_faltantes)

    hashes_c1 = obtener_hashes_carpeta(dir_1, recursivo=recursivo)
    hashes_c2 = obtener_hashes_carpeta(dir_2, recursivo=recursivo)

    set_hashes_c1 = set(hashes_c1.keys())
    dir_faltantes.mkdir(parents=True, exist_ok=True)

    copiadas = 0
    ya_existian_en_c1 = 0

    for digest, rutas_c2 in hashes_c2.items():
        if digest in set_hashes_c1:
            ya_existian_en_c1 += len(rutas_c2)
            continue

        for origen in rutas_c2:
            ruta_relativa = origen.relative_to(dir_2)
            destino = dir_faltantes / ruta_relativa
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(origen, destino)
            copiadas += 1

    print(f"Carpeta 1 ({dir_1}): {len(set_hashes_c1)} hashes únicos")
    print(f"Imágenes en Carpeta 2 ya presentes en Carpeta 1: {ya_existian_en_c1}")
    print(f"Imágenes copiadas a '{dir_faltantes}': {copiadas}")


if __name__ == "__main__":
    CARPETA_1 = r"entrada/carpeta_1"
    CARPETA_2 = r"entrada/carpeta_2"
    CARPETA_FALTANTES = r"salida\faltantes"

    copiar_faltantes_carpeta2(
        carpeta_1=CARPETA_1,
        carpeta_2=CARPETA_2,
        carpeta_faltantes=CARPETA_FALTANTES,
        recursivo=True,
    )