---
name: recreate
description: Recreate a specific existing object as close to 1:1 as possible, from attached photos, a product link or a named product. Load first, before research, whenever the user wants a real thing copied rather than a new design.
---
# Recreate an object 1:1

The goal is a part that could replace the original: same outline, same
proportions, same features in the same places, same sizes. Nobody reviews
your work after you, so you are the final check. Work from evidence (drawings,
specs, measured pixels), never from what the object "usually" looks like.

## 1. Gather references

- Collect several views: front, side, top, underside, close-ups of features,
  and any dimensioned drawing or spec sheet. Download at full resolution.
- Rank them in notes.md under "References". For each: file, what it shows,
  whether it is straight-on (square to one face, little perspective) or
  angled, and its scale source. Straight-on images and drawings are the ones
  you measure from and overlay on. Angled photos are only for checking shape.
- Confirm every image is the exact model (number, variant, size). A
  near-identical sibling with a different length ruins a 1:1 copy.
- Scale, best first:
  1. A photo on the Panda measuring mat. The app rectifies it on arrival
     (the message names the true-scale file, 10 px/mm). Measure the outline
     there: no perspective, no scale guess.
  2. A drawing callout or a spec (overall length, hole spacing, thread size).
  3. A known rectangle lying flat in the photo (credit card 85.6 x 53.98 mm,
     A4 sheet 210 x 297, a ruler): rectify(image, corners, size_mm) gives a
     true-scale view of that plane. Read the corners from a view_image grid.
  4. A standard part in view (M-screw, coin) for a rough scale.
  5. Nothing gives a scale: finish the model from your best estimate, mark
     every dependent size (est.), and in your summary ask for the one to three
     measurements that would fix it ("overall length, tip to tip"), or for a
     photo from above on the measuring mat (attach a photo and the composer
     offers it). Never present an estimated scale as measured.

## 2. Inventory every feature

Zoom into every region of every reference with view_image(crop=..., grid=true).
Write a checklist table in notes.md before modeling:

| # | feature | where (image, px) | size | source | status |
|---|---------|-------------------|------|--------|--------|

Include what people miss: edge radii versus chamfers, which edges are sharp,
draft, wall thickness changes, ribs and pockets underneath, countersinks and
counterbores, slot ends, bosses, the exact cross-section of bars and rods,
where a bend starts and ends, how far each hole sits from the edges, and
asymmetries (a hole off centre, one side longer).

## 3. Measure

- On a rectified image (-true.png) every pixel is 1/px_per_mm mm: measure
  edges and holes directly with opencv (contours, Hough circles) in bash.
  Remember only the contact outline is true scale; take heights from a side
  photo or ask.

- Read drawing callouts first; they win over everything else.
- In straight-on images, measure in pixels with a grid crop or opencv
  (edges, Hough circles for holes). mm = px / (px per mm from the scale feature).
  Measure from the image at full resolution, not a downscaled view.
- Cross-check each key size two ways: in two images, or as a ratio
  (width / length, hole pitch / width) that must agree. Compute in bash.
- Perspective: only measure features that lie in the same plane as the
  scale feature. Lens distortion bends straight edges near the frame borders.
- Record each value with its source: (drawing), (spec), (measured: image, px,
  scale) or (est.).

## 4. Model

Model the checklist, item by item, with every size a named variable. Keep the
coordinate frame simple (main face on a principal plane) so the views below
match the photos. Load smooth-joints if features meet.

## 5. Compare until it matches

Do these in order. Fix and re-run between passes.

1. **Outline overlay.** For each straight-on or rectified reference, run compare(image,
   view, points) with two or more calibration points far apart (two
   hole centres, or the two ends). Read px values from a view_image grid crop.
   Every red model edge should sit on the image's edge. Fix anything off by
   more than about 0.5 mm or 1 % of the part size, whichever is larger. A
   residual over 4 px means a calibration point is misplaced or a spacing is wrong.
2. **Detail overlays.** Run compare again with crop=[x, y, w, h] around each
   hole, slot, bend and end shape. The same points still calibrate it; a crop
   only zooms.
3. **Angled views.** For each angled photo, render the closest view beside
   it: render(views=["iso"], reference=...). Then pair each feature:
   render(focus={"at": [x, y, z], "size": 20}, reference=photo,
   reference_crop=[x, y, w, h]). Check shape, edge rounding, depth and
   thickness, which an outline cannot show.
4. **Numbers.** Measure the model's own key ratios (bounding_box, distances
   between hole centres) in bash and compare them with the image ratios from step 3.
5. **Checklist.** Mark each row matched, fixed or "deviates: why" in
   notes.md. You are done only when every row has a status and the outline
   overlays line up.

## 6. Summary

State what was matched against which reference, the scale source, every
estimated dimension the user should measure, and any deliberate deviation
(printability, thicker plastic, a hidden feature that could not be seen).
