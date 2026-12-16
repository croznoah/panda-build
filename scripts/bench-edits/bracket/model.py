import panda
from build123d import Location

shapes = panda.parts("bracket")
panda.export(shapes["bracket"], "bracket", label="Bracket")
panda.export(shapes["bracket"].moved(Location((100, 0, 0))), "bracket_2", label="Bracket")
