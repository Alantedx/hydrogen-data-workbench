"""Physics-constrained automatic XPS peak fitting for Mg-H & catalyst systems."""
from .fitter import fit_dataset, fit_region
from .io import Spectrum, load_xps_source
from .library import load_xps_library

__all__ = ["Spectrum", "load_xps_source", "load_xps_library", "fit_region", "fit_dataset"]
