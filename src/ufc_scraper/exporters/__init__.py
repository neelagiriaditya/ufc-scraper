"""
Public entry point for the `exporters` package.

    from ufc_scraper.exporters import CsvExporter
    await CsvExporter(db, output_dir).export_all()

This is what main.py imports when pipeline.export_csv is true in
config.yaml.
"""

from ufc_scraper.exporters.csv_exporter import CsvExporter

__all__ = ["CsvExporter"]