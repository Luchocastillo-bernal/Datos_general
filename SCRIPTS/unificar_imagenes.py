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


def recolectar_imagenes(carpeta: Path, recursivo: bool = True) -> list[tuple[str, Path, Path]]:
    """
    Devuelve una lista de tuplas: (hash_sha256, ruta_origen, ruta_relativa).
    """
    if not carpeta.exists() or not carpeta.is_dir():
        raise FileNotFoundError(f"La carpeta no existe o no es válida: {carpeta}")

    patron = "**/*" if recursivo else "*"
    elementos: list[tuple[str, Path, Path]] = []

    for ruta in carpeta.glob(patron):
        if ruta.is_file() and ruta.suffix.lower() in EXTENSIONES_IMAGEN:
            digest = calcular_sha256(ruta)
            elementos.append((digest, ruta, ruta.relative_to(carpeta)))

    return elementos


def resolver_destino_sin_colision(destino_base: Path, digest: str) -> Path:
    """Evita sobrescribir si ya existe otro archivo distinto con la misma ruta relativa."""
    if not destino_base.exists():
        return destino_base
    return destino_base.with_name(f"{destino_base.stem}_{digest[:8]}{destino_base.suffix}")


def consolidar_imagenes_unicas(
    carpeta_1: str,
    carpeta_2: str,
    carpeta_unificada: str,
    recursivo: bool = True,
) -> None:
    dir_1 = Path(carpeta_1)
    dir_2 = Path(carpeta_2)
    dir_unificada = Path(carpeta_unificada)

    imgs_1 = recolectar_imagenes(dir_1, recursivo=recursivo)
    imgs_2 = recolectar_imagenes(dir_2, recursivo=recursivo)

    dir_unificada.mkdir(parents=True, exist_ok=True)
    hashes_vistos: set[str] = set()

    copiadas_c1 = 0
    copiadas_c2 = 0
    omitidas_duplicadas = 0

    # Prioridad a Carpeta 1 y luego a Carpeta 2
    for origen_tag, registros in (("C1", imgs_1), ("C2", imgs_2)):
        for digest, ruta_origen, ruta_relativa in registros:
            if digest in hashes_vistos:
                omitidas_duplicadas += 1
                continue

            hashes_vistos.add(digest)
            destino = resolver_destino_sin_colision(dir_unificada / ruta_relativa, digest)
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ruta_origen, destino)

            if origen_tag == "C1":
                copiadas_c1 += 1
            else:
                copiadas_c2 += 1

    print(f"Carpeta unificada: {dir_unificada}")
    print(f"Copiadas desde Carpeta 1: {copiadas_c1}")
    print(f"Añadidas desde Carpeta 2: {copiadas_c2}")
    print(f"Total imágenes únicas en carpeta unificada: {len(hashes_vistos)}")
    print(f"Duplicados omitidos (entre carpetas e internos): {omitidas_duplicadas}")


if __name__ == "__main__":
    CARPETA_1 = r"C:\Users\LINA\Downloads\Av 1 de Mayo"
    CARPETA_2 = r"C:\Users\LINA\Downloads\av 1 de mayo_2"
    CARPETA_UNIFICADA = r"C:\Users\LINA\Downloads\Av 1 de Mayo_unificada"

    consolidar_imagenes_unicas(
        carpeta_1=CARPETA_1,
        carpeta_2=CARPETA_2,
        carpeta_unificada=CARPETA_UNIFICADA,
        recursivo=True,
    )