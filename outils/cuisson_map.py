"""Raccourci : lance le script du plugin (Plugins/EconomicCookTool/Content/Python/cuisson_map.py)."""
import os, runpy, sys
ICI = os.path.dirname(os.path.abspath(__file__))
S = os.path.join(ICI, "..", "Plugins", "EconomicCookTool", "Content", "Python", "cuisson_map.py")
sys.argv[0] = S
runpy.run_path(S, run_name="__main__")
