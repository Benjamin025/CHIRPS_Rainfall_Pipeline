"""
CHIRPS v3.0 AFRICA WORKFLOW: DOWNLOAD + VALIDATION PIPELINE
Downloads CHIRPS v3.0 monthly Africa GeoTIFFs and validates them.

CHIRPS = Climate Hazards Group InfraRed Precipitation with Station data
- Resolution: 0.05° (~5.5 km)
- Coverage: Africa continent (pre-clipped by CHC, no post-processing needed)
- Period: 1981 to near-present
- Units: mm/month (ALREADY IN FINAL UNITS, no conversion needed)
- Format: GeoTIFF (.tif, NOT gzipped, downloaded directly)
"""

import re
import time
import calendar
import traceback
import warnings
import urllib.request
import urllib.error
from pathlib import Path
from datetime import datetime as dt

warnings.filterwarnings('ignore')

# Try to import processing dependencies
try:
    import rasterio
    import numpy as np
    HAS_RASTERIO = True
except ImportError:
    print("⚠️ rasterio not installed. Install with: pip install rasterio numpy")
    HAS_RASTERIO = False

try:
    import matplotlib
    import matplotlib.pyplot as plt
    import matplotlib.colors as colors
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False


class CHIRPSCompleteWorkflow:
    """Complete CHIRPS v3.0 Africa workflow: download, organize, validate"""

    # Africa endpoint (files are pre-clipped to Africa and are plain .tif)
    BASE_URL = "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/monthly/africa/tifs"

    def __init__(self, base_dir=None, version="3.0", product_type="final"):
        """
        Parameters:
        -----------
        base_dir : str or Path
            Base directory for all CHIRPS data
        version : str
            CHIRPS version (Africa endpoint is v3.0)
        product_type : str
            "final" or "prelim" (informational label used in logs)
        """
        self.version = version
        self.product_type = product_type

        if base_dir is None:
            self.base_dir = Path.home() / "Documents" / "Benjamin" / "CHIRPS" / "CHIRPS_Africa"
        else:
            self.base_dir = Path(base_dir)

        # No raw_gz folder needed anymore: v3.0 files are plain .tif
        self.dirs = {
            'geotiffs': self.base_dir / "geotiffs",   # Downloaded .tif files (MAIN OUTPUT)
            'previews': self.base_dir / "previews",   # Preview images
            'metadata': self.base_dir / "metadata",   # Metadata files
            'logs':     self.base_dir / "logs"        # Download/process logs
        }

        for name, path in self.dirs.items():
            path.mkdir(parents=True, exist_ok=True)
            print(f"  Created: {name}/")

        print(f"\n🌍 CHIRPS v{version} {'PRELIMINARY' if product_type == 'prelim' else 'FINAL'} — AFRICA WORKFLOW")
        print(f"📁 Base directory: {self.base_dir}")
        print(f"🔗 Source URL    : {self.BASE_URL}")
        print(f"🌍 Coverage      : Africa continent (pre-clipped by CHC)")
        print(f"📏 Resolution    : 0.05° (~5.5 km)")
        print(f"📊 Units         : mm/month (no conversion needed)")
        print("=" * 70)

    # =========================================================================
    # FILE NAMING AND URL METHODS
    # =========================================================================

    def build_filename(self, year, month):
        """Build CHIRPS Africa filename. Format: chirps-v3.0.YYYY.MM.tif"""
        return f"chirps-v3.0.{year}.{month:02d}.tif"

    def get_file_url(self, year, month):
        """Get download URL for a specific month"""
        filename = self.build_filename(year, month)
        url = f"{self.BASE_URL}/{filename}"
        return url, filename

    # =========================================================================
    # DOWNLOAD METHODS
    # =========================================================================

    def download_single_file(self, year, month, max_retries=3):
        """
        Download a single monthly CHIRPS Africa GeoTIFF (no extraction needed).

        Returns:
        --------
        Path to the .tif file, or None if failed
        """
        year_tif_dir = self.dirs['geotiffs'] / str(year)
        year_tif_dir.mkdir(exist_ok=True)

        url, filename = self.get_file_url(year, month)
        tif_path = year_tif_dir / filename

        # Skip if already downloaded
        if tif_path.exists() and tif_path.stat().st_size > 0:
            size_mb = tif_path.stat().st_size / (1024 * 1024)
            print(f"  ✓ Already exists: {filename} ({size_mb:.1f} MB)")
            return tif_path

        temp_path = tif_path.with_name(filename + ".downloading")

        def progress_callback(count, block_size, total_size):
            if total_size > 0:
                percent = min(100, int(count * block_size * 100 / total_size))
                mb_downloaded = min(count * block_size, total_size) / (1024 * 1024)
                mb_total = total_size / (1024 * 1024)
                print(f"  Progress: {percent}% ({mb_downloaded:.1f}/{mb_total:.1f} MB)", end='\r')

        for attempt in range(max_retries):
            try:
                print(f"  Downloading... (attempt {attempt + 1}/{max_retries})")

                if attempt > 0:
                    wait_time = 2 ** attempt
                    print(f"  Waiting {wait_time}s...")
                    time.sleep(wait_time)

                # Download to a temp file first, then rename (avoids partial files)
                urllib.request.urlretrieve(url, temp_path, reporthook=progress_callback)

                if not temp_path.exists() or temp_path.stat().st_size == 0:
                    raise RuntimeError("Downloaded file is empty")

                temp_path.replace(tif_path)

                size_mb = tif_path.stat().st_size / (1024 * 1024)
                print(f"\n  ✅ Downloaded: {filename} ({size_mb:.1f} MB)")
                return tif_path

            except urllib.error.HTTPError as e:
                print(f"\n  ❌ HTTP Error {e.code}")
                if e.code == 404:
                    print(f"  File not found (may not be released yet): {url}")
                    break
            except Exception as e:
                print(f"\n  ❌ Error: {e}")

            # Clean up any partial file before retrying
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass

        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass

        print(f"  ❌ Failed: {filename}")
        return None

    def download_year_range(self, start_year=1981, end_year=None):
        """
        Download all files for a range of years.

        Parameters:
        -----------
        start_year : int
            Starting year (default: 1981)
        end_year : int
            Ending year (default: current year). Capped at the current year.
        """
        now = dt.now()
        if end_year is None or end_year > now.year:
            end_year = now.year

        print(f"\n📥 DOWNLOADING AFRICA DATA: {start_year} to {end_year}")
        print("=" * 70)

        downloaded_files = []
        failed_months = []

        for year in range(start_year, end_year + 1):
            print(f"\n📅 Year {year}:")

            # Don't request months that cannot exist yet
            end_month = now.month if year == now.year else 12

            for month in range(1, end_month + 1):
                print(f"\n  Month {month:02d}:")

                tif_path = self.download_single_file(year, month)

                if tif_path and tif_path.exists():
                    downloaded_files.append((year, month, tif_path))
                else:
                    failed_months.append((year, month))

                time.sleep(0.5)  # be polite to the server

        print("\n" + "=" * 70)
        print("📊 DOWNLOAD SUMMARY")
        print("=" * 70)
        print(f"Successfully available: {len(downloaded_files)} files")
        print(f"Failed: {len(failed_months)} files")

        if failed_months:
            print("\nFailed months:")
            for year, month in failed_months[:20]:
                print(f"  {year}-{month:02d}")
            if len(failed_months) > 20:
                print(f"  ... and {len(failed_months) - 20} more")

        self._create_download_log(downloaded_files, failed_months)

        return downloaded_files

    def _create_download_log(self, downloaded_files, failed_months):
        """Create a log of downloaded files"""
        log_file = self.dirs['logs'] / f"download_log_{dt.now().strftime('%Y%m%d_%H%M%S')}.txt"

        with open(log_file, 'w', encoding='utf-8') as f:
            f.write("=" * 70 + "\n")
            f.write(f"CHIRPS v{self.version} ({self.product_type.upper()}) AFRICA DOWNLOAD LOG\n")
            f.write("=" * 70 + "\n\n")

            f.write(f"Download date: {dt.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"Source URL: {self.BASE_URL}\n")
            f.write(f"Total available: {len(downloaded_files)}\n")
            f.write(f"Total failed: {len(failed_months)}\n\n")

            f.write("DOWNLOADED FILES:\n")
            f.write("-" * 50 + "\n")
            for year, month, tif_path in downloaded_files:
                size_mb = tif_path.stat().st_size / (1024 * 1024) if tif_path.exists() else 0
                f.write(f"{year}-{month:02d}: {tif_path.name} ({size_mb:.1f} MB)\n")

            if failed_months:
                f.write("\nFAILED DOWNLOADS:\n")
                f.write("-" * 50 + "\n")
                for year, month in failed_months:
                    f.write(f"{year}-{month:02d}\n")

        print(f"\n📝 Download log saved: {log_file}")

    # =========================================================================
    # VALIDATION AND METADATA METHODS
    # =========================================================================

    @staticmethod
    def _parse_year_month(filename):
        """Extract (year, month) from chirps-v3.0.YYYY.MM.tif"""
        match = re.search(r'chirps-v[\d.]+?\.(\d{4})\.(\d{2})\.tif', filename)
        if match:
            return int(match.group(1)), int(match.group(2))
        return None

    def validate_single_file(self, tif_path, create_preview=True):
        """Validate a CHIRPS GeoTIFF file and create metadata"""

        tif_path = Path(tif_path)
        print(f"\n🔍 Validating: {tif_path.name}")
        print("-" * 50)

        parsed = self._parse_year_month(tif_path.name)
        if parsed is None:
            print("  ⚠️ Could not extract date from filename")
            return None
        year, month = parsed

        try:
            with rasterio.open(tif_path) as src:
                print(f"  CRS: {src.crs}")
                print(f"  Shape: {src.shape}")
                print(f"  Bounds: {src.bounds}")
                print(f"  NoData: {src.nodata}")

                data = src.read(1)

                # Exclude nodata and NaN
                mask = np.isfinite(data)
                if src.nodata is not None:
                    mask &= (data != src.nodata)
                valid_data = data[mask]

                if valid_data.size == 0:
                    print("  ❌ No valid pixels found")
                    return None

                stats = {
                    'min': float(np.min(valid_data)),
                    'max': float(np.max(valid_data)),
                    'mean': float(np.mean(valid_data)),
                    'std': float(np.std(valid_data)),
                    'valid_pixels': int(valid_data.size)
                }

                print(f"  Min: {stats['min']:.2f} mm/month")
                print(f"  Max: {stats['max']:.2f} mm/month")
                print(f"  Mean: {stats['mean']:.2f} mm/month")
                print(f"  Valid pixels: {stats['valid_pixels']:,}")

                metadata_dir = self.dirs['metadata'] / str(year)
                metadata_dir.mkdir(exist_ok=True)
                metadata_path = metadata_dir / f"CHIRPS_{year}_{month:02d}_metadata.txt"

                self._create_metadata(
                    metadata_path=metadata_path,
                    tif_file=tif_path.name,
                    year=year,
                    month=month,
                    crs=str(src.crs),
                    bounds=src.bounds,
                    shape=src.shape,
                    stats=stats
                )

                if create_preview and HAS_MATPLOTLIB:
                    preview_dir = self.dirs['previews'] / str(year)
                    preview_dir.mkdir(exist_ok=True)
                    preview_path = preview_dir / f"CHIRPS_{year}_{month:02d}_preview.png"

                    self._create_preview(
                        data=data,
                        bounds=src.bounds,
                        output_path=preview_path,
                        year=year,
                        month=month,
                        nodata=src.nodata
                    )

                print(f"  ✅ Validated: {tif_path.name}")
                return stats

        except Exception as e:
            print(f"  ❌ Validation error: {e}")
            traceback.print_exc()
            return None

    def _create_metadata(self, metadata_path, tif_file, year, month, crs, bounds, shape, stats):
        """Create metadata file"""
        try:
            with open(metadata_path, 'w', encoding='utf-8') as f:
                f.write("=" * 60 + "\n")
                f.write(f"CHIRPS v{self.version} MONTHLY METADATA — AFRICA\n")
                f.write("=" * 60 + "\n\n")

                f.write(f"Processing Date: {dt.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write(f"File: {tif_file}\n\n")

                f.write(f"Year: {year}\n")
                f.write(f"Month: {month} ({calendar.month_name[month]})\n\n")

                f.write("GEOSPATIAL INFORMATION:\n")
                f.write(f"  CRS: {crs}\n")
                f.write(f"  Bounds: {bounds}\n")
                f.write(f"  Shape (rows, cols): {shape}\n\n")

                f.write("STATISTICS (mm/month):\n")
                f.write(f"  Minimum: {stats['min']:.2f}\n")
                f.write(f"  Maximum: {stats['max']:.2f}\n")
                f.write(f"  Mean: {stats['mean']:.2f}\n")
                f.write(f"  Std Dev: {stats['std']:.2f}\n")
                f.write(f"  Valid pixels: {stats['valid_pixels']:,}\n\n")

                f.write("DATA INFORMATION:\n")
                f.write(f"  Dataset: CHIRPS v{self.version} — Africa\n")
                f.write("  Resolution: 0.05° (~5.5 km)\n")
                f.write("  Coverage: Africa continent (pre-clipped by CHC)\n")
                f.write("  Units: mm/month (no conversion needed)\n")
                f.write("  Source: Climate Hazards Center, UCSB\n")
                f.write(f"  URL: {self.BASE_URL}\n")

        except Exception as e:
            print(f"    ⚠️ Metadata error: {e}")

    def _create_preview(self, data, bounds, output_path, year, month, nodata=None):
        """Create preview plot"""
        try:
            fig, ax = plt.subplots(figsize=(10, 12))

            plot_data = data.astype('float32').copy()
            if nodata is not None:
                plot_data[plot_data == nodata] = np.nan
            plot_data[~np.isfinite(plot_data)] = np.nan

            # Mask zeros/negatives for log-scale visualization
            plot_data[plot_data <= 0] = np.nan

            if np.all(np.isnan(plot_data)):
                print("    ⚠️ Preview skipped: no positive values")
                plt.close(fig)
                return

            # Compatible with old and new matplotlib versions
            try:
                cmap = matplotlib.colormaps['YlGnBu'].copy()
            except AttributeError:
                cmap = plt.get_cmap('YlGnBu').copy()
            cmap.set_bad('#cccccc', 1.0)

            extent = [bounds.left, bounds.right, bounds.bottom, bounds.top]

            im = ax.imshow(
                plot_data,
                cmap=cmap,
                extent=extent,
                interpolation='nearest',
                aspect='auto',
                norm=colors.LogNorm(vmin=1, vmax=max(float(np.nanmax(plot_data)), 10))
            )

            cbar = plt.colorbar(im, ax=ax, extend='max', pad=0.02, fraction=0.046)
            cbar.set_label('Precipitation (mm/month)', fontsize=12)

            month_name = calendar.month_name[month]
            ax.set_title(f'CHIRPS v{self.version} Africa - {month_name} {year}',
                         fontsize=14, fontweight='bold')
            ax.set_xlabel('Longitude', fontsize=12)
            ax.set_ylabel('Latitude', fontsize=12)
            ax.grid(True, alpha=0.3)

            plt.tight_layout()
            plt.savefig(output_path, dpi=150, bbox_inches='tight')
            plt.close(fig)

            print(f"    ✅ Preview saved: {output_path.name}")

        except Exception as e:
            print(f"    ⚠️ Preview error: {e}")

    def validate_all_files(self, start_year=1981, end_year=None, create_previews=True):
        """Validate all downloaded files"""

        if end_year is None:
            end_year = dt.now().year

        print(f"\n🔍 VALIDATING ALL FILES: {start_year} to {end_year}")
        print("=" * 70)

        if not HAS_RASTERIO:
            print("❌ rasterio not available. Install with: pip install rasterio numpy")
            return []

        validated_files = []
        failed_files = []

        for year in range(start_year, end_year + 1):
            year_tif_dir = self.dirs['geotiffs'] / str(year)

            if not year_tif_dir.exists():
                print(f"\n📁 Year {year}: No geotiff directory")
                continue

            tif_files = list(year_tif_dir.glob("*.tif"))

            if not tif_files:
                print(f"\n📁 Year {year}: No TIF files found")
                continue

            print(f"\n📁 Year {year}: {len(tif_files)} files to validate")

            for tif_file in sorted(tif_files):
                result = self.validate_single_file(tif_file, create_previews)

                if result:
                    validated_files.append(tif_file)
                else:
                    failed_files.append(tif_file)

        print("\n" + "=" * 70)
        print("📊 VALIDATION SUMMARY")
        print("=" * 70)
        print(f"Successfully validated: {len(validated_files)} files")
        print(f"Failed: {len(failed_files)} files")

        if failed_files:
            print("\nFailed files:")
            for file in failed_files[:10]:
                print(f"  {file.name}")
            if len(failed_files) > 10:
                print(f"  ... and {len(failed_files) - 10} more")

        self._create_validation_log(validated_files, failed_files)

        return validated_files

    def _create_validation_log(self, validated_files, failed_files):
        """Create validation log"""
        log_file = self.dirs['logs'] / f"validation_log_{dt.now().strftime('%Y%m%d_%H%M%S')}.txt"

        with open(log_file, 'w', encoding='utf-8') as f:
            f.write("=" * 70 + "\n")
            f.write(f"CHIRPS v{self.version} AFRICA VALIDATION LOG\n")
            f.write("=" * 70 + "\n\n")

            f.write(f"Validation date: {dt.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"Total validated: {len(validated_files)}\n")
            f.write(f"Total failed: {len(failed_files)}\n\n")

            f.write("VALIDATED FILES:\n")
            f.write("-" * 50 + "\n")
            for filepath in validated_files:
                size_mb = filepath.stat().st_size / (1024 * 1024) if filepath.exists() else 0
                f.write(f"{filepath.name} ({size_mb:.1f} MB)\n")

            if failed_files:
                f.write("\nFAILED FILES:\n")
                f.write("-" * 50 + "\n")
                for filepath in failed_files:
                    f.write(f"{filepath.name}\n")

        print(f"\n📝 Validation log saved: {log_file}")

    # =========================================================================
    # COMPLETE WORKFLOW
    # =========================================================================

    def run_complete_workflow(self, start_year=1981, end_year=None, skip_download=False):
        """Run complete workflow: download and validate"""

        print("\n" + "=" * 70)
        print(f"🚀 CHIRPS v{self.version} AFRICA COMPLETE WORKFLOW")
        print("=" * 70)

        if not HAS_RASTERIO:
            print("❌ Missing dependency: rasterio")
            print("Install with: pip install rasterio numpy")
            return

        if not skip_download:
            print("\n📥 STEP 1: DOWNLOADING DATA")
            print("-" * 70)
            self.download_year_range(start_year, end_year)
        else:
            print("\n📥 STEP 1: SKIPPING DOWNLOAD (using existing files)")

        print("\n🔍 STEP 2: VALIDATING DATA")
        print("-" * 70)
        self.validate_all_files(start_year, end_year)

        print("\n" + "=" * 70)
        print("🎉 WORKFLOW COMPLETE!")
        print("=" * 70)

        total_geotiffs = sum(1 for _ in self.dirs['geotiffs'].rglob("*.tif"))
        total_previews = sum(1 for _ in self.dirs['previews'].rglob("*.png"))

        print("\n📁 DIRECTORY STRUCTURE:")
        for name, path in self.dirs.items():
            if name == 'logs':
                continue
            file_count = len([p for p in path.rglob("*") if p.is_file()])
            print(f"  {name}/ - {file_count} files")

        print("\n📊 OUTPUT STATISTICS:")
        print(f"  GeoTIFF files: {total_geotiffs}")
        print(f"  Preview images: {total_previews}")

        print("\n🎯 TO USE IN QGIS:")
        print("  1. Open QGIS")
        print("  2. Add basemap (XYZ Tiles → OpenStreetMap)")
        print(f"  3. Load GeoTIFFs from: {self.dirs['geotiffs']}")
        print("  4. Files are already georeferenced and ready to use!")

        print("\n💡 DATA NOTES:")
        print("  • Downloaded from the Africa-specific CHC v3.0 endpoint")
        print("  • Pre-clipped to Africa, no extra processing needed")
        print("  • Files are plain .tif (no .gz extraction step)")
        print("  • Data is ALREADY in mm/month (no conversion needed)")
        print("  • Resolution: 0.05° (~5.5 km)")

        print(f"\n📁 Full output at: {self.base_dir}")


# =============================================================================
# MAIN EXECUTION
# =============================================================================

def _ask_year(prompt, default):
    value = input(prompt).strip()
    return int(value) if value.isdigit() else default


def main():
    """Interactive menu"""

    current_year = dt.now().year

    print("\n" + "=" * 70)
    print("🌍 CHIRPS AFRICA WORKFLOW MANAGER")
    print("=" * 70)
    print(f"Downloads CHIRPS v3.0 Africa data (1981-{current_year}) as monthly GeoTIFFs")
    print(f"Source: {CHIRPSCompleteWorkflow.BASE_URL}")
    print("Resolution: 0.05° | Units: mm/month")
    print("=" * 70)

    workflow = CHIRPSCompleteWorkflow(version="3.0", product_type="final")

    while True:
        print("\n📋 MAIN MENU:")
        print("1. Run complete workflow (download + validate)")
        print(f"2. Download only (1981-{current_year})")
        print("3. Validate only (using existing downloads)")
        print("4. Check directory structure")
        print("5. Download specific year range")
        print("6. Exit")

        choice = input("\nChoice (1-6): ").strip()

        if choice == '1':
            print("\n🚀 COMPLETE WORKFLOW")
            print("=" * 70)

            start_year = _ask_year("Start year [default: 1981]: ", 1981)
            end_year = _ask_year(f"End year [default: {current_year}]: ", current_year)

            total_months = (end_year - start_year + 1) * 12
            size_estimate = total_months * 3 / 1024  # rough ~3 MB per Africa file

            print(f"\n⚠️ This will process up to {total_months} months")
            print(f"   Approximate total download size: {size_estimate:.1f} GB")

            confirm = input("Continue? (y/n): ").strip().lower()
            if confirm == 'y':
                workflow.run_complete_workflow(start_year, end_year)
            else:
                print("Operation cancelled")

        elif choice == '2':
            print("\n📥 DOWNLOAD ONLY")
            print("=" * 70)

            start_year = _ask_year("Start year [default: 1981]: ", 1981)
            end_year = _ask_year(f"End year [default: {current_year}]: ", current_year)

            workflow.download_year_range(start_year, end_year)

        elif choice == '3':
            print("\n🔍 VALIDATE ONLY")
            print("=" * 70)

            start_year = _ask_year("Start year [default: 1981]: ", 1981)
            end_year = _ask_year(f"End year [default: {current_year}]: ", current_year)

            create_previews = input("Create preview images? (y/n) [default: y]: ").strip().lower() != 'n'

            workflow.validate_all_files(start_year, end_year, create_previews)

        elif choice == '4':
            print("\n📁 DIRECTORY STRUCTURE")
            print("=" * 70)

            for name, path in workflow.dirs.items():
                if path.exists():
                    file_count = len([p for p in path.rglob("*") if p.is_file()])
                    dir_count = len([p for p in path.rglob("*") if p.is_dir()])
                    print(f"{name}/ - {file_count} files, {dir_count} subdirectories")
                else:
                    print(f"{name}/ - NOT CREATED")

        elif choice == '5':
            print("\n📥 DOWNLOAD SPECIFIC RANGE")
            print("=" * 70)

            start_year = _ask_year("Start year: ", 1981)
            end_year = _ask_year("End year: ", current_year)

            workflow.download_year_range(start_year, end_year)

        elif choice == '6':
            print("\n👋 Goodbye!")
            break

        else:
            print("❌ Invalid choice")


# =============================================================================
# QUICK START (for testing)
# =============================================================================

def quick_start():
    """Quick start for testing with small range"""

    print("\n" + "=" * 70)
    print("🚀 CHIRPS AFRICA WORKFLOW QUICK START")
    print("=" * 70)
    print("Testing with 2023-2024 (2 years) — Africa monthly data")
    print("=" * 70)

    workflow = CHIRPSCompleteWorkflow(version="3.0", product_type="final")
    workflow.run_complete_workflow(start_year=2023, end_year=2024)

    print("\n✅ Quick start complete!")
    print(f"Check output in: {workflow.base_dir}")


# =============================================================================
# DIRECT EXECUTION
# =============================================================================

if __name__ == "__main__":
    missing_deps = []
    try:
        import rasterio  # noqa: F401
    except ImportError:
        missing_deps.append("rasterio")

    try:
        import numpy  # noqa: F401
    except ImportError:
        missing_deps.append("numpy")

    if missing_deps:
        print(f"❌ Missing dependencies: {', '.join(missing_deps)}")
        print("\nInstall with:")
        print("  pip install rasterio numpy matplotlib")
        print("\nThen run the script again.")
        raise SystemExit(1)

    print("\nSelect execution mode:")
    print("1. Complete workflow (1981-present)")
    print("2. Quick start (test with 2023-2024)")
    print("3. Interactive menu")

    mode = input("\nMode (1-3): ").strip()

    if mode == '1':
        workflow = CHIRPSCompleteWorkflow(version="3.0", product_type="final")
        workflow.run_complete_workflow(start_year=1981)
    elif mode == '2':
        quick_start()
    elif mode == '3':
        main()
    else:
        print("❌ Invalid mode. Using interactive menu.")
        main()