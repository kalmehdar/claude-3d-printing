// Name keychain: a name in Latin or Arabic letters, the tag follows the letters, two colours, no painting.
// Workshop's "Make it yours" sets `name` and `font` and renders each part (needs OpenSCAD and the fonts:
// Liberation Sans, and Amiri for Arabic). One STL per colour:
//   part = "body"  the tag and the key ring   (colour 1, e.g. black)
//   part = "name"  the raised letters         (colour 2, e.g. white)
//   part = "all"   both, for the preview

part = "all";

name     = "Alex";
font     = "Liberation Sans:style=Bold";   // Arabic: "Amiri:style=Bold"
size     = 11;     // letter height, mm (about the cap height for Latin)
spacing  = 1.0;    // letter spacing; 1.05 opens up a short name

base_t   = 2.4;    // tag thickness, mm
pad      = 2.6;    // how far the tag reaches past the letters
name_t   = 1.0;    // raised letters, mm (5 layers at 0.2)
sink     = 0.4;    // letters sit this far down in a pocket in the tag, so they are locked in

ring_od  = 10;     // key ring loop, outside
ring_id  = 4.6;    // hole: a 4 mm split ring or a lanyard cord passes
ring_gap = 1.0;    // loop overlaps the tag by this much, so it never prints as a separate piece

$fn = 48;

module letters() {
  text(name, size = size, font = font, halign = "left", valign = "center", spacing = spacing);
}

// The tag: the letters grown by `pad` and closed up, so counters (the holes in a, e, o) and the
// gaps between letters fill in, plus the loop on the left.
module tag2d() {
  difference() {
    union() {
      offset(r = -2) offset(r = pad + 2) letters();
      translate([-(ring_od / 2 - ring_gap) - pad, 0]) circle(d = ring_od);
      // a bridge from the loop to the first letter, for names that start low or high (Arabic)
      translate([-(ring_od / 2 - ring_gap) - pad, -ring_od / 4]) square([ring_od / 2 + pad + 1, ring_od / 2]);
    }
    translate([-(ring_od / 2 - ring_gap) - pad, 0]) circle(d = ring_id);
  }
}

// the letters sit in a pocket `sink` deep, so the two colours meet face to face and never share a volume
module body() {
  difference() {
    linear_extrude(base_t) tag2d();
    translate([0, 0, base_t - sink]) linear_extrude(sink + 0.01) letters();
  }
}

module raised() { translate([0, 0, base_t - sink]) linear_extrude(name_t + sink) letters(); }

if (part == "body") body();
else if (part == "name") raised();
else { color("#1d1d1f") body(); color("#f2f2f2") raised(); }
