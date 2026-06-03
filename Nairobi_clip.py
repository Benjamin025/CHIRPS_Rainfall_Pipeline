"""
CHIRPS Rainfall GeoTIFF Clipping Script
========================================
Clips CHIRPS monthly rainfall GeoTIFFs (Africa extent) to a Nairobi shapefile.
Saves outputs organized by year and month.

Dependencies:
    pip install rasterio geopandas shapely tqdm
"""

import os
import re
from pathlib import Path

import rasterio
from rasterio.mask import mask
from rasterio.crs import CRS
import geopandas as gpd
from shapely.geometry import mapping
from tqdm import tqdm


# ─── CONFIGURATION — update these three paths before running ─────────────────

INPUT_DIR   = r"/home/benjamin/Documents/Benjamin/CHIRPS/CHIRPS_Africa/geotiffs"       # folder containing CHIRPS .tif files
SHAPEFILE   = r"/home/benjamin/Documents/Benjamin/CHIRPS/Nairobi/Nairobi_Adm1.shp"   # path to Nairobi .shp file
OUTPUT_DIR  = r"/home/benjamin/Documents/Benjamin/CHIRPS/Nairobi_geotiffs"                # folder where clipped files will be saved

# Optional settings
PATTERN         = "*.tif"           # change to "*.tiff" if your files use that extension
YEAR_SUBFOLDERS = True              # True  → output/1981/nairobi_chirps_1981_01.tif
                                    # False → output/nairobi_chirps_1981_01.tif
PREFIX          = "nairobi_chirps"  # output filename prefix
SKIP_EXISTING   = True              # skip files already clipped (safe to re-run)

# ─────────────────────────────────────────────────────────────────────────────


# ─── Helpers ────────────────────────────────────────────────────────────────

def parse_year_month(filename: str):
    """
    Extract year and month from a CHIRPS filename.

    Supports common naming patterns:
      - chirps-v2.0.1981.01.tif
      - chirps_1981_01.tif
      - CHIRPS_198101.tif
      - chirps-v2.0.1981.01.days_p05.tif
      - Any file containing YYYYMM or YYYY.MM or YYYY_MM
    """
    name = Path(filename).stem  # strip extension

    # Pattern 1: YYYY.MM  (e.g. 1981.01)
    m = re.search(r'(\d{4})\.(\d{2})', name)
    if m:
        return int(m.group(1)), int(m.group(2))

    # Pattern 2: YYYY_MM  (e.g. 1981_01)
    m = re.search(r'(\d{4})_(\d{2})', name)
    if m:
        return int(m.group(1)), int(m.group(2))

    # Pattern 3: YYYYMM   (e.g. 198101)
    m = re.search(r'(\d{4})(\d{2})(?!\d)', name)
    if m:
        year, month = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12:
            return year, month

    return None, None


def load_shapefile(shp_path: str):
    """Load shapefile and return geometry list in WGS84 (EPSG:4326)."""
    gdf = gpd.read_file(shp_path)

    if gdf.crs is None:
        print("  [WARNING] Shapefile has no CRS defined. Assuming WGS84 (EPSG:4326).")
        gdf = gdf.set_crs("EPSG:4326")
    else:
        gdf = gdf.to_crs("EPSG:4326")

    # Dissolve all features into a single geometry (handles multi-part shapefiles)
    dissolved = gdf.dissolve()
    geometries = [mapping(geom) for geom in dissolved.geometry]
    return geometries


def clip_raster(src_path: str, geometries: list, dst_path: str):
    """Clip a raster to the provided geometries and save the result."""
    with rasterio.open(src_path) as src:
        # Reproject geometry to raster CRS if needed
        if src.crs and src.crs != CRS.from_epsg(4326):
            gdf_temp = gpd.GeoDataFrame(
                geometry=gpd.GeoSeries.from_wkt(
                    [g['coordinates'] for g in geometries],
                    crs="EPSG:4326"
                )
            )
            gdf_temp = gdf_temp.to_crs(src.crs)
            clip_geoms = [mapping(geom) for geom in gdf_temp.geometry]
        else:
            clip_geoms = geometries

        out_image, out_transform = mask(src, clip_geoms, crop=True, nodata=src.nodata)
        out_meta = src.meta.copy()
        out_meta.update({
            "driver": "GTiff",
            "height": out_image.shape[1],
            "width": out_image.shape[2],
            "transform": out_transform,
            "compress": "lzw",        # lossless compression to keep files small
            "tiled": True,
            "blockxsize": 256,
            "blockysize": 256,
        })

    os.makedirs(os.path.dirname(dst_path), exist_ok=True)
    with rasterio.open(dst_path, "w", **out_meta) as dest:
        dest.write(out_image)


# ─── Main ────────────────────────────────────────────────────────────────────

def main():
    # ── Validate inputs ──────────────────────────────────────────────────────
    input_dir = Path(INPUT_DIR)
    if not input_dir.exists():
        raise FileNotFoundError(f"Input directory not found: {input_dir}")

    shp_path = Path(SHAPEFILE)
    if not shp_path.exists():
        raise FileNotFoundError(f"Shapefile not found: {shp_path}")

    output_dir = Path(OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    # ── Collect input files ──────────────────────────────────────────────────
    tif_files = sorted(input_dir.rglob(PATTERN))
    if not tif_files:
        print(f"[!] No files matching '{PATTERN}' found in {input_dir}")
        return

    print(f"Found {len(tif_files)} GeoTIFF file(s) in: {input_dir}")

    # ── Load shapefile once ───────────────────────────────────────────────────
    print(f"Loading shapefile: {shp_path}")
    geometries = load_shapefile(str(shp_path))
    print(f"  -> Shapefile loaded ({len(geometries)} geometry/geometries after dissolve)")

    # ── Process each file ─────────────────────────────────────────────────────
    skipped, processed, failed = 0, 0, 0

    for tif in tqdm(tif_files, desc="Clipping", unit="file"):
        year, month = parse_year_month(tif.name)

        if year is None or month is None:
            tqdm.write(f"  [SKIP] Cannot parse year/month from: {tif.name}")
            skipped += 1
            continue

        # Build output path
        if YEAR_SUBFOLDERS:
            out_subdir = output_dir / str(year)
        else:
            out_subdir = output_dir

        out_filename = f"{PREFIX}_{year}_{month:02d}.tif"
        out_path = out_subdir / out_filename

        if SKIP_EXISTING and out_path.exists():
            skipped += 1
            continue

        try:
            clip_raster(str(tif), geometries, str(out_path))
            processed += 1
        except Exception as e:
            tqdm.write(f"  [ERROR] {tif.name}: {e}")
            failed += 1

    # ── Summary ───────────────────────────────────────────────────────────────
    print("\n" + "=" * 50)
    print(f"  Done!")
    print(f"  Processed : {processed}")
    print(f"  Skipped   : {skipped}")
    print(f"  Failed    : {failed}")
    print(f"  Output dir: {output_dir}")
    print("=" * 50)


if __name__ == "__main__":
    main()