import panda
from params import BEARING_W, BOSS_L, COVER_GAP, WALL

shapes = panda.parts("housing", "cover")
panda.export(shapes["housing"], "housing", label="Housing", material="AL6061", process="cnc")
panda.export(shapes["cover"], "cover", label="Cover", material="AL6061", process="cnc")

panda.requirement("Cover clear of housing", panda.interference(shapes["housing"], shapes["cover"], "housing", "cover"), "<=", 0.5, "mm3")
panda.requirement("Bearing seat length", WALL + BOSS_L, ">=", BEARING_W, "mm", "6202 width")
panda.requirement("Cover lip clearance", COVER_GAP, "between", (0.2, 0.6), "mm", "slip fit")
panda.min_wall("housing", 2.5, "Thinnest housing wall")
panda.requirement("Single solid housing", len(shapes["housing"].solids()) == 1, "is", True)
panda.requirement("Single solid cover", len(shapes["cover"].solids()) == 1, "is", True)
