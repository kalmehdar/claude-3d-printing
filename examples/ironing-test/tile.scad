// Ironing test tile: a wide flat top (where the Yusuf streaked) and a low tab carrying the variant number.
n = 1;
translate([-20, -20, 0]) {
cube([40, 40, 4]);
translate([12, -12, 0]) cube([16, 12.5, 2]);
translate([20, -6, 2]) linear_extrude(1.2) text(str(n), size = 8, font = "Liberation Sans:style=Bold", halign = "center", valign = "center");
}
